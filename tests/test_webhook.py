"""Tests for the webhook: which events get queued, and how duplicates are avoided.

Everything is faked: no real GitHub, no real Gemini, and a throwaway SQLite file instead
of the real database. Run from the project root:

    python -m unittest discover -s tests -v
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest import mock

warnings.filterwarnings("ignore")

# These must be set BEFORE app.py is imported, because it reads them at import time.
_TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["GITHUB_TOKEN"] = "fake-token"
os.environ["GEMINI_API_KEY"] = "fake-key"
os.environ["WEBHOOK_SECRET"] = "test-secret"
os.environ["GEMINI_MIN_SECONDS_BETWEEN_CALLS"] = "0"  # no waiting between fake AI calls
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as appmod  # noqa: E402
from db import SessionLocal, Review, ReviewJob  # noqa: E402
import jobs  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from findings import Finding  # noqa: E402
from github import GithubException  # noqa: E402

REPO = "owner/repo"
SHA_1 = "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
SHA_2 = "2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


def post_event(client, action, sha=SHA_1, pr_number=7):
    """Send a signed 'pull_request' webhook, exactly the way GitHub would."""
    payload = {
        "action": action,
        "repository": {"full_name": REPO},
        "pull_request": {"number": pr_number, "head": {"sha": sha}},
    }
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": signature})


def save_old_review(sha, pr_number=7):
    with SessionLocal() as session:
        session.add(Review(repo_name=REPO, pr_number=pr_number, head_sha=sha, files_count=1, review_text="old"))
        session.commit()


def all_reviews():
    with SessionLocal() as session:
        return session.query(Review).all()


def all_jobs():
    with SessionLocal() as session:
        return session.query(ReviewJob).order_by(ReviewJob.id).all()


class Base(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(appmod.app)
        with SessionLocal() as session:
            session.query(Review).delete()
            session.query(ReviewJob).delete()
            session.commit()


class Signature(unittest.TestCase):
    """The check that a webhook really came from GitHub."""

    BODY = b'{"action": "opened"}'

    def sign(self, body, secret=b"test-secret"):
        return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()

    def test_correct_signature_is_accepted(self):
        self.assertTrue(appmod.verify_signature(self.BODY, self.sign(self.BODY)))

    def test_wrong_secret_is_rejected(self):
        self.assertFalse(appmod.verify_signature(self.BODY, self.sign(self.BODY, b"guess")))

    def test_changed_message_is_rejected(self):
        self.assertFalse(appmod.verify_signature(self.BODY + b" ", self.sign(self.BODY)))

    def test_missing_signature_is_rejected(self):
        self.assertFalse(appmod.verify_signature(self.BODY, None))
        self.assertFalse(appmod.verify_signature(self.BODY, ""))


class WebhookDecisions(Base):
    """Does the webhook put a job in the queue when it should, and only then?"""

    def queued(self):
        return [(j.repo_name, j.pr_number, j.head_sha, j.status) for j in all_jobs()]

    def test_bad_signature_is_rejected(self):
        response = self.client.post("/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=wrong"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.queued(), [])

    def test_opened_reopened_and_synchronize_are_queued(self):
        for i, action in enumerate(("opened", "reopened", "synchronize")):
            response = post_event(self.client, action, pr_number=10 + i)
            self.assertEqual(response.json(), {"status": "queued"}, action)
        self.assertEqual(len(all_jobs()), 3)

    def test_other_actions_are_ignored(self):
        for action in ("labeled", "closed", "edited", "assigned"):
            response = post_event(self.client, action)
            self.assertEqual(response.json(), {"status": "ok"}, action)
        self.assertEqual(self.queued(), [])

    def test_a_commit_that_was_already_reviewed_is_skipped(self):
        save_old_review(SHA_1)
        response = post_event(self.client, "reopened", sha=SHA_1)
        self.assertEqual(response.json()["status"], "skipped")
        self.assertEqual(self.queued(), [])

    def test_a_new_commit_on_a_reviewed_pr_is_queued_again(self):
        save_old_review(SHA_1)
        response = post_event(self.client, "synchronize", sha=SHA_2)
        self.assertEqual(response.json(), {"status": "queued"})
        self.assertEqual(self.queued(), [(REPO, 7, SHA_2, "waiting")])

    def test_same_commit_on_a_different_pr_is_not_confused(self):
        save_old_review(SHA_1, pr_number=7)
        post_event(self.client, "opened", sha=SHA_1, pr_number=8)
        self.assertEqual(self.queued(), [(REPO, 8, SHA_1, "waiting")])

    def test_a_second_event_for_a_queued_commit_is_skipped(self):
        first = post_event(self.client, "opened")
        second = post_event(self.client, "opened")  # GitHub resent it, nothing finished yet
        self.assertEqual(first.json(), {"status": "queued"})
        self.assertEqual(second.json()["status"], "skipped")
        self.assertEqual(len(all_jobs()), 1)

    def test_if_the_history_check_fails_we_still_queue(self):
        with mock.patch.object(appmod, "SessionLocal", side_effect=RuntimeError("db down")):
            self.assertFalse(appmod.already_reviewed(REPO, 7, SHA_1))  # fails open
        response = post_event(self.client, "opened")
        self.assertEqual(response.json(), {"status": "queued"})

    def test_if_the_job_cannot_be_written_github_gets_an_error(self):
        with mock.patch.object(appmod.jobs, "enqueue_job", side_effect=RuntimeError("db down")):
            response = post_event(self.client, "opened")
        self.assertEqual(response.status_code, 503)


class QueueRules(Base):
    """The queue itself (jobs.py): claiming, retrying, recovering, duplicates."""

    def test_duplicate_job_is_rejected_by_the_database(self):
        self.assertTrue(jobs.enqueue_job(REPO, 7, SHA_1))
        self.assertFalse(jobs.enqueue_job(REPO, 7, SHA_1))
        self.assertEqual(len(all_jobs()), 1)

    def test_oldest_job_is_taken_first_and_only_once(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.enqueue_job(REPO, 8, SHA_1)
        first = jobs.claim_next_job()
        second = jobs.claim_next_job()
        third = jobs.claim_next_job()
        self.assertEqual((first.pr_number, second.pr_number, third), (7, 8, None))
        self.assertEqual(first.attempts, 1)

    def test_a_running_job_cannot_be_queued_again(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.claim_next_job()  # now running
        self.assertFalse(jobs.enqueue_job(REPO, 7, SHA_1))

    def test_a_finished_job_can_be_queued_again(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        job = jobs.claim_next_job()
        jobs.complete_job(job.id)
        self.assertTrue(jobs.enqueue_job(REPO, 7, SHA_1))
        self.assertEqual(all_jobs()[0].status, "waiting")

    def test_success_marks_the_job_done(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        seen = []
        self.assertTrue(jobs.run_one(seen.append))
        self.assertEqual(seen[0].pr_number, 7)
        self.assertEqual(all_jobs()[0].status, "done")
        self.assertFalse(jobs.run_one(seen.append))  # queue is empty now

    def test_a_crash_sends_the_job_back_for_a_later_retry(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.run_one(mock.Mock(side_effect=RuntimeError("GitHub is down")))
        job = all_jobs()[0]
        self.assertEqual((job.status, job.attempts), ("waiting", 1))
        self.assertIn("GitHub is down", job.last_error)
        self.assertIsNone(jobs.claim_next_job())  # not ready yet: it must wait before the retry

    def test_after_too_many_crashes_the_job_is_marked_failed(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        for _ in range(jobs.MAX_ATTEMPTS):
            with SessionLocal() as session:  # skip the waiting time between tries
                session.query(ReviewJob).update({"run_after": jobs._now()})
                session.commit()
            jobs.run_one(mock.Mock(side_effect=RuntimeError("boom")))
        job = all_jobs()[0]
        self.assertEqual((job.status, job.attempts), ("failed", jobs.MAX_ATTEMPTS))

    def test_a_job_stuck_in_running_is_put_back(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.claim_next_job()  # the "server" now dies without finishing it
        with SessionLocal() as session:
            long_ago = jobs._now() - jobs.timedelta(seconds=jobs.STUCK_AFTER_SECONDS + 60)
            session.query(ReviewJob).update({"started_at": long_ago})
            session.commit()
        self.assertEqual(jobs.requeue_stuck_jobs(), 1)
        self.assertEqual(all_jobs()[0].status, "waiting")
        self.assertIsNotNone(jobs.claim_next_job())

    def test_a_job_that_is_only_slow_is_not_touched(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.claim_next_job()
        self.assertEqual(jobs.requeue_stuck_jobs(), 0)
        self.assertEqual(all_jobs()[0].status, "running")

    def test_the_real_worker_loop_processes_a_job_in_the_background(self):
        import threading
        jobs.enqueue_job(REPO, 7, SHA_1)
        done = threading.Event()
        stop = threading.Event()
        worker = threading.Thread(target=jobs.run_worker, args=(lambda job: done.set(), stop))
        worker.start()
        try:
            self.assertTrue(done.wait(timeout=10), "the worker never took the job")
        finally:
            stop.set()
            worker.join(timeout=10)
        self.assertFalse(worker.is_alive())

    def test_an_idle_worker_does_not_keep_asking_the_database_but_wakes_for_a_new_job(self):
        import threading
        import time
        done, stop = threading.Event(), threading.Event()
        with mock.patch.object(jobs, "claim_next_job", wraps=jobs.claim_next_job) as looked:
            worker = threading.Thread(target=jobs.run_worker, args=(lambda job: done.set(), stop))
            worker.start()
            try:
                time.sleep(3)
                self.assertEqual(looked.call_count, 1)  # looked once, then rested
                jobs.enqueue_job(REPO, 7, SHA_1)
                self.assertTrue(done.wait(timeout=5), "a new job did not wake the worker")
            finally:
                stop.set()
                worker.join(timeout=10)
        self.assertFalse(worker.is_alive())

    def test_the_worker_rests_only_until_a_retry_is_due(self):
        self.assertEqual(jobs.seconds_until_next_job(), jobs.IDLE_CHECK_SECONDS)
        jobs.enqueue_job(REPO, 7, SHA_1)
        jobs.run_one(mock.Mock(side_effect=RuntimeError("boom")))  # retry in 60 seconds
        self.assertTrue(50 < jobs.seconds_until_next_job() <= 60)

    def test_health_page_answers_the_ping_without_the_database(self):
        with mock.patch.object(appmod, "SessionLocal", side_effect=AssertionError("database used")):
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(self.client.head("/health").status_code, 200)

    def test_only_old_finished_jobs_are_deleted(self):
        old = jobs._now() - jobs.timedelta(days=jobs.KEEP_DONE_JOBS_DAYS + 1)
        new = jobs._now() - jobs.timedelta(days=1)
        rows = [(1, "done", old), (2, "done", new), (3, "failed", old), (4, "waiting", old), (5, "running", None)]
        with SessionLocal() as session:
            for number, status, finished in rows:
                session.add(ReviewJob(repo_name=REPO, pr_number=number, head_sha=SHA_1,
                                      status=status, finished_at=finished))
            session.commit()
        save_old_review(SHA_1)
        self.assertEqual(jobs.delete_old_jobs(), 1)
        self.assertEqual([j.pr_number for j in all_jobs()], [2, 3, 4, 5])
        self.assertEqual(len(all_reviews()), 1)  # the history is not touched

    def test_the_worker_starts_and_stops_with_the_server(self):
        started = []
        with mock.patch.object(appmod.jobs, "run_worker", side_effect=lambda handler, stop: started.append(handler)):
            with TestClient(appmod.app):
                pass
        self.assertEqual(started, [appmod.handle_job])


def fake_github(pr, config_text=None):
    """A fake GitHub. config_text is the content of .reviewer.yml (None = no such file)."""
    fake_gh = mock.Mock()
    repo = fake_gh.get_repo.return_value
    repo.get_pull.return_value = pr
    if config_text is None:
        repo.get_contents.side_effect = GithubException(404, {}, {})
    else:
        repo.get_contents.return_value = mock.Mock(decoded_content=config_text.encode())
    return fake_gh


class FakePR:
    def __init__(self, patches):
        self.files = [mock.Mock(filename=name, patch=patch) for name, patch in patches]
        self.create_issue_comment = mock.Mock()
        self.create_review = mock.Mock()
        self.head = mock.Mock(sha=SHA_1)

    def posted(self):
        """The summary text of the review that was posted."""
        return self.create_review.call_args.kwargs["body"]

    def get_files(self):
        return self.files


class FakeGraph:
    """Stands in for the LangGraph pipeline. It calls the AI once, like the real one."""

    def __init__(self, ask):
        self.ask = ask

    def invoke(self, state):
        text = self.ask("review this")
        return {"summary": text, "findings": [], "notes": [text]}


class ProcessReview(Base):
    """What process_pr_review does once the worker has started it."""

    def run_review(self, pr, ai_answer="- real bug on line 3", sha=SHA_1, config_text=None):
        fake_gh = fake_github(pr, config_text)
        with mock.patch.object(appmod, "gh", fake_gh), \
                mock.patch.object(appmod, "ask_gemini", return_value=ai_answer), \
                mock.patch.object(appmod, "make_graph", side_effect=lambda ask, ask_json, **kw: FakeGraph(ask)):
            appmod.process_pr_review(REPO, 7, sha)

    def test_good_review_is_posted_with_the_commit_and_saved(self):
        pr = FakePR([("a.py", "+x")])
        self.run_review(pr)
        comment = pr.posted()
        self.assertIn("1111111", comment)  # short commit id shown in the PR
        self.assertIn("real bug on line 3", comment)
        saved = all_reviews()
        self.assertEqual([(r.head_sha, r.files_count) for r in saved], [(SHA_1, 1)])
        self.assertTrue(appmod.already_reviewed(REPO, 7, SHA_1))

    def test_failed_ai_review_is_not_remembered_so_it_can_be_retried(self):
        pr = FakePR([("a.py", "+x")])
        self.run_review(pr, ai_answer=appmod.PART_UNAVAILABLE_MSG)
        pr.create_review.assert_called_once()  # the user still sees a message
        self.assertEqual([r.head_sha for r in all_reviews()], [None])
        self.assertFalse(appmod.already_reviewed(REPO, 7, SHA_1))

    def test_pr_with_nothing_to_review_is_remembered_so_it_is_not_repeated(self):
        pr = FakePR([("image.png", None)])
        self.run_review(pr)
        self.assertIn("No reviewable code changes", pr.create_issue_comment.call_args.args[0])
        self.assertTrue(appmod.already_reviewed(REPO, 7, SHA_1))
        self.assertEqual(all_reviews()[0].files_count, 0)

    def test_a_github_crash_reaches_the_queue_which_retries_the_job(self):
        jobs.enqueue_job(REPO, 7, SHA_1)
        fake_gh = mock.Mock()
        fake_gh.get_repo.side_effect = RuntimeError("GitHub is down")
        with mock.patch.object(appmod, "gh", fake_gh):
            jobs.run_one(appmod.handle_job)
        self.assertEqual(all_jobs()[0].status, "waiting")  # will be tried again


class ReviewWithRealGraph(Base):
    """The real graph, with only Gemini and GitHub faked."""

    def run_review(self, pr, gemini, config_text=None):
        fake_gh = fake_github(pr, config_text)
        with mock.patch.object(appmod, "gh", fake_gh), \
                mock.patch.object(appmod, "generate_with_retry", side_effect=gemini):
            appmod.process_pr_review(REPO, 7, SHA_1)
        return pr.posted()

    def test_findings_reach_the_comment_with_their_line(self):
        def gemini(prompt, config=None):
            self.assertIsNotNone(config)  # every call asks for the JSON form
            return json.dumps([{"file": "a.py", "line": 1, "severity": "High",
                                "problem": "divides by zero", "fix": "check first"}])

        pr = FakePR([("a.py", "@@ -0,0 +1 @@\n+x = 1 / 0")])
        comment = self.run_review(pr, gemini)
        self.assertIn("1 issue(s) found:** 1 High", comment)
        self.assertNotIn("divides by zero", comment)  # it is on the line, not repeated on top
        inline = pr.create_review.call_args.kwargs["comments"]
        self.assertEqual(inline, [{"path": "a.py", "line": 1, "side": "RIGHT",
                                   "body": "**High:** divides by zero\n\n**Fix:** check first"}])
        self.assertTrue(appmod.already_reviewed(REPO, 7, SHA_1))

    def test_unreachable_ai_never_says_no_issues_and_is_not_remembered(self):
        comment = self.run_review(FakePR([("a.py", "@@ -0,0 +1 @@\n+x")]), lambda prompt, config=None: None)
        self.assertIn(appmod.PART_UNAVAILABLE_MSG, comment)
        self.assertNotIn("No issues found", comment)
        self.assertFalse(appmod.already_reviewed(REPO, 7, SHA_1))

    def test_unreadable_form_falls_back_to_a_text_review(self):
        def gemini(prompt, config=None):
            return "not json" if config else "- text bug on line 1"

        comment = self.run_review(FakePR([("a.py", "@@ -0,0 +1 @@\n+x")]), gemini)
        self.assertIn("text bug on line 1", comment)

    def test_the_same_line_is_not_reported_twice_by_the_cross_file_step(self):
        def gemini(prompt, config=None):
            name = "b.py" if "File: b.py" in prompt and "ALL the files" not in prompt else "a.py"
            return json.dumps([{"file": name, "line": 1, "severity": "Low", "problem": "bug", "fix": ""}])

        patch = "@@ -0,0 +1 @@\n+x"
        pr = FakePR([("a.py", patch), ("b.py", patch)])
        self.run_review(pr, gemini)
        places = [(c["path"], c["line"]) for c in pr.create_review.call_args.kwargs["comments"]]
        self.assertEqual(places, [("a.py", 1), ("b.py", 1)])


class WholeJourney(Base):
    """Webhook -> queue -> worker -> graph -> review on GitHub, with only the outside world faked."""

    def test_a_bug_between_two_files_ends_up_on_its_line(self):
        def gemini(prompt, config=None):
            if "ALL the files" not in prompt:
                return "[]"  # each file looks fine on its own
            return json.dumps([{"file": "b.py", "line": 2, "severity": "High",
                                "problem": "wrong number of arguments", "fix": ""}])

        pr = FakePR([("a.py", "@@ -0,0 +1 @@\n+def f(x): pass"), ("b.py", "@@ -0,0 +1,2 @@\n+from a import f\n+f(1, 2)")])
        self.assertEqual(post_event(self.client, "opened").json(), {"status": "queued"})
        with mock.patch.object(appmod, "gh", fake_github(pr)), \
                mock.patch.object(appmod, "generate_with_retry", side_effect=gemini):
            self.assertTrue(jobs.run_one(appmod.handle_job))

        comments = pr.create_review.call_args.kwargs["comments"]
        self.assertEqual([(c["path"], c["line"]) for c in comments], [("b.py", 2)])
        self.assertEqual(all_jobs()[0].status, "done")
        self.assertEqual(post_event(self.client, "reopened").json()["status"], "skipped")


class SettingsFileInReview(Base):
    """.reviewer.yml changes what is reviewed and how."""

    PATCH = "@@ -0,0 +1 @@\n+x"

    def run_review(self, pr, config_text):
        self.prompts = []

        def gemini(prompt, config=None):
            self.prompts.append(prompt)
            return "[]"

        with mock.patch.object(appmod, "gh", fake_github(pr, config_text)), \
                mock.patch.object(appmod, "generate_with_retry", side_effect=gemini):
            appmod.process_pr_review(REPO, 7, SHA_1)

    def test_ignored_files_are_not_sent_and_extra_rules_are(self):
        pr = FakePR([("a.py", self.PATCH), ("docs/b.py", self.PATCH)])
        self.run_review(pr, "ignore: ['docs/']\nextra_rules: Report every print call.")
        self.assertEqual(len(self.prompts), 1)
        self.assertNotIn("docs/b.py", self.prompts[0])
        self.assertIn("Report every print call.", self.prompts[0])
        self.assertIn("1 file(s) skipped", pr.posted())
        self.assertIn("No issues found", pr.posted())  # a note must not hide the verdict

    def test_max_files_limits_the_review(self):
        pr = FakePR([("a.py", self.PATCH), ("b.py", self.PATCH)])
        self.run_review(pr, "max_files: 1")
        self.assertIn("only the first 1 of 2 files", pr.posted())

    def test_broken_file_still_reviews_and_says_so(self):
        pr = FakePR([("a.py", self.PATCH)])
        self.run_review(pr, "ignore: [")
        self.assertIn("not valid YAML", pr.posted())
        self.assertIn("No issues found", pr.posted())

    def test_everything_ignored(self):
        pr = FakePR([("a.py", self.PATCH)])
        self.run_review(pr, "ignore: ['*.py']")
        self.assertEqual(self.prompts, [])
        self.assertIn("skipped because of", pr.create_issue_comment.call_args.args[0])


class PostReview(unittest.TestCase):
    def post(self, findings, pr=None):
        self.pr = pr or FakePR([])
        appmod.post_review(mock.Mock(), self.pr, SHA_1, "TITLE", findings, [])
        return self.pr.create_review.call_args.kwargs

    def bug(self, line=3, problem="bug"):
        return Finding("a.py", line, "Low", problem)

    def test_a_finding_without_a_line_goes_in_the_summary(self):
        sent = self.post([self.bug(line=None, problem="somewhere")])
        self.assertEqual(sent["comments"], [])
        self.assertIn("somewhere", sent["body"])

    def test_extra_comments_over_the_limit_go_in_the_summary(self):
        sent = self.post([self.bug(line=i) for i in range(1, 26)])
        self.assertEqual(len(sent["comments"]), appmod.MAX_INLINE_COMMENTS)
        self.assertIn("line 25", sent["body"])

    def test_rejected_line_comments_are_posted_in_the_summary_instead(self):
        pr = FakePR([])
        pr.create_review.side_effect = [GithubException(422, {}, {}), None]
        sent = self.post([self.bug(problem="rejected one")], pr)
        self.assertEqual(sent["comments"], [])
        self.assertIn("rejected one", sent["body"])

    def test_other_github_errors_are_left_to_the_job_queue(self):
        pr = FakePR([])
        pr.create_review.side_effect = GithubException(500, {}, {})
        with self.assertRaises(GithubException):
            self.post([self.bug()], pr)

    def test_no_line_comments_if_a_newer_commit_was_pushed(self):
        pr = FakePR([])
        pr.head.sha = SHA_2
        sent = self.post([self.bug()], pr)
        self.assertEqual(sent["comments"], [])
        self.assertIn("line 3", sent["body"])


class CallSpacing(unittest.TestCase):
    def test_calls_are_kept_apart_by_the_minimum_gap(self):
        appmod._last_call_time = 0.0
        with mock.patch.object(appmod, "MIN_SECONDS_BETWEEN_CALLS", 10), \
                mock.patch.object(appmod.time, "sleep") as fake_sleep, \
                mock.patch.object(appmod.time, "time", return_value=1000.0):
            appmod.wait_for_turn()           # first call ever: no waiting
            fake_sleep.assert_not_called()
            appmod.wait_for_turn()           # same moment again: must wait the full gap
            self.assertAlmostEqual(fake_sleep.call_args.args[0], 10.0)
        appmod._last_call_time = 0.0


class FailureReasons(unittest.TestCase):
    def setUp(self):
        appmod._quota_blocked_until = 0.0

    def tearDown(self):
        appmod._quota_blocked_until = 0.0

    def test_the_reason_is_named_in_plain_words(self):
        cases = {
            "400 API key not valid. Please pass a valid API key.": "the Gemini API key was rejected",
            "403 PERMISSION_DENIED": "the Gemini API key was rejected",
            "404 models/xyz is not found": "the Gemini model was not found",
            "429 RESOURCE_EXHAUSTED too many requests": "Gemini is busy (too many requests per minute)",
            "quota PerDay used up": "the Gemini daily limit is used up",
            "something strange": "an unexpected error from Gemini",
        }
        for error_text, expected in cases.items():
            self.assertEqual(appmod.describe_ai_error(Exception(error_text)), expected, error_text)

    def test_a_rejected_key_is_not_retried_and_the_message_says_why(self):
        fake_client = mock.Mock()
        fake_client.models.generate_content.side_effect = Exception("400 API key not valid")
        with mock.patch.object(appmod, "client", fake_client), \
                mock.patch.object(appmod.time, "sleep") as fake_sleep:
            answer = appmod.ask_gemini("hi")
        self.assertEqual(fake_client.models.generate_content.call_count, 1)  # no retries
        fake_sleep.assert_not_called()
        self.assertTrue(answer.startswith(appmod.PART_UNAVAILABLE_MSG))
        self.assertIn("API key was rejected", answer)

    def test_the_whole_review_message_also_names_the_reason(self):
        fake_client = mock.Mock()
        fake_client.models.generate_content.side_effect = Exception("404 model not found")
        with mock.patch.object(appmod, "client", fake_client):
            answer = appmod.get_ai_review("diff")
        self.assertTrue(answer.startswith(appmod.AI_UNAVAILABLE_MSG))
        self.assertIn("model was not found", answer)


class StartupCheck(unittest.TestCase):
    def test_missing_secret_stops_the_app_with_a_clear_message(self):
        with mock.patch.object(appmod, "WEBHOOK_SECRET", None):
            with self.assertRaises(RuntimeError) as ctx:
                appmod.check_required_settings()
        self.assertIn("WEBHOOK_SECRET", str(ctx.exception))

    def test_all_settings_present_is_fine(self):
        appmod.check_required_settings()  # must not raise


class QuotaHandling(unittest.TestCase):
    def setUp(self):
        appmod._quota_blocked_until = 0.0

    def tearDown(self):
        appmod._quota_blocked_until = 0.0

    def test_daily_quota_error_is_not_retried(self):
        fake_client = mock.Mock()
        fake_client.models.generate_content.side_effect = Exception(
            "429 Quota exceeded: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
        with mock.patch.object(appmod, "client", fake_client), \
                mock.patch.object(appmod.time, "sleep") as fake_sleep:
            self.assertIsNone(appmod.generate_with_retry("hi"))
        self.assertEqual(fake_client.models.generate_content.call_count, 1)  # no retries
        fake_sleep.assert_not_called()                              # no waiting

    def test_after_daily_quota_later_calls_do_not_reach_gemini(self):
        fake_client = mock.Mock()
        fake_client.models.generate_content.side_effect = Exception("quota PerDay used up")
        with mock.patch.object(appmod, "client", fake_client):
            appmod.generate_with_retry("one")
            appmod.generate_with_retry("two")
        self.assertEqual(fake_client.models.generate_content.call_count, 1)

    def test_per_minute_error_is_still_retried(self):
        fake_client = mock.Mock()
        ok = mock.Mock(text="fine")
        fake_client.models.generate_content.side_effect = [Exception("429 too many requests per minute"), ok]
        with mock.patch.object(appmod, "client", fake_client), \
                mock.patch.object(appmod.time, "sleep"):
            self.assertEqual(appmod.generate_with_retry("hi"), "fine")
        self.assertEqual(fake_client.models.generate_content.call_count, 2)


if __name__ == "__main__":
    unittest.main()
