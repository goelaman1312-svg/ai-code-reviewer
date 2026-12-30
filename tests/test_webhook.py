"""Tests for the webhook: which events get reviewed, and how duplicates are avoided.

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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as appmod  # noqa: E402
from db import SessionLocal, Review  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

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


class Base(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(appmod.app)
        with SessionLocal() as session:
            session.query(Review).delete()
            session.commit()
        appmod._in_progress.clear()


class WebhookDecisions(Base):
    """Does the webhook start a review when it should, and only then?"""

    def test_bad_signature_is_rejected(self):
        with mock.patch.object(appmod, "process_pr_review") as review:
            response = self.client.post("/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=wrong"})
        self.assertEqual(response.status_code, 403)
        review.assert_not_called()

    def test_opened_reopened_and_synchronize_are_reviewed(self):
        for action in ("opened", "reopened", "synchronize"):
            appmod._in_progress.clear()
            with mock.patch.object(appmod, "process_pr_review") as review:
                response = post_event(self.client, action)
            self.assertEqual(response.json(), {"status": "ok"}, action)
            review.assert_called_once_with(REPO, 7, SHA_1)

    def test_other_actions_are_ignored(self):
        for action in ("labeled", "closed", "edited", "assigned"):
            with mock.patch.object(appmod, "process_pr_review") as review:
                response = post_event(self.client, action)
            self.assertEqual(response.json(), {"status": "ok"}, action)
            review.assert_not_called()

    def test_a_commit_that_was_already_reviewed_is_skipped(self):
        save_old_review(SHA_1)
        with mock.patch.object(appmod, "process_pr_review") as review:
            response = post_event(self.client, "reopened", sha=SHA_1)
        self.assertEqual(response.json()["status"], "skipped")
        review.assert_not_called()

    def test_a_new_commit_on_a_reviewed_pr_is_reviewed_again(self):
        save_old_review(SHA_1)
        with mock.patch.object(appmod, "process_pr_review") as review:
            response = post_event(self.client, "synchronize", sha=SHA_2)
        self.assertEqual(response.json(), {"status": "ok"})
        review.assert_called_once_with(REPO, 7, SHA_2)

    def test_same_commit_on_a_different_pr_is_not_confused(self):
        save_old_review(SHA_1, pr_number=7)
        with mock.patch.object(appmod, "process_pr_review") as review:
            post_event(self.client, "opened", sha=SHA_1, pr_number=8)
        review.assert_called_once_with(REPO, 8, SHA_1)

    def test_a_second_event_while_the_first_review_runs_is_skipped(self):
        with mock.patch.object(appmod, "process_pr_review") as review:
            first = post_event(self.client, "opened")
            second = post_event(self.client, "opened")  # GitHub resent it, nothing finished yet
        self.assertEqual(first.json(), {"status": "ok"})
        self.assertEqual(second.json()["status"], "skipped")
        review.assert_called_once()

    def test_if_the_history_check_fails_we_still_review(self):
        with mock.patch.object(appmod, "SessionLocal", side_effect=RuntimeError("db down")), \
                mock.patch.object(appmod, "process_pr_review") as review:
            response = post_event(self.client, "opened")
        self.assertEqual(response.json(), {"status": "ok"})
        review.assert_called_once()


class FakePR:
    def __init__(self, patches):
        self.files = [mock.Mock(filename=name, patch=patch) for name, patch in patches]
        self.create_issue_comment = mock.Mock()

    def get_files(self):
        return self.files


class FakeGraph:
    """Stands in for the LangGraph pipeline. It calls the AI once, like the real one."""

    def __init__(self, ask):
        self.ask = ask

    def invoke(self, state):
        return {"summary": self.ask("review this")}


class ProcessReview(Base):
    """What process_pr_review does once it has been started."""

    def run_review(self, pr, ai_answer="- real bug on line 3", sha=SHA_1):
        appmod.claim_review(REPO, 7, sha)  # the webhook does this before starting the task
        fake_gh = mock.Mock()
        fake_gh.get_repo.return_value.get_pull.return_value = pr
        with mock.patch.object(appmod, "gh", fake_gh), \
                mock.patch.object(appmod, "ask_gemini", return_value=ai_answer), \
                mock.patch.object(appmod, "make_graph", side_effect=lambda ask: FakeGraph(ask)):
            appmod.process_pr_review(REPO, 7, sha)

    def test_good_review_is_posted_with_the_commit_and_saved(self):
        pr = FakePR([("a.py", "+x")])
        self.run_review(pr)
        comment = pr.create_issue_comment.call_args.args[0]
        self.assertIn("1111111", comment)  # short commit id shown in the PR
        self.assertIn("real bug on line 3", comment)
        saved = all_reviews()
        self.assertEqual([(r.head_sha, r.files_count) for r in saved], [(SHA_1, 1)])
        self.assertTrue(appmod.already_reviewed(REPO, 7, SHA_1))
        self.assertNotIn((REPO, 7, SHA_1), appmod._in_progress)  # claim released

    def test_failed_ai_review_is_not_remembered_so_it_can_be_retried(self):
        pr = FakePR([("a.py", "+x")])
        self.run_review(pr, ai_answer=appmod.PART_UNAVAILABLE_MSG)
        pr.create_issue_comment.assert_called_once()  # the user still sees a message
        self.assertEqual([r.head_sha for r in all_reviews()], [None])
        self.assertFalse(appmod.already_reviewed(REPO, 7, SHA_1))

    def test_pr_with_nothing_to_review_is_remembered_so_it_is_not_repeated(self):
        pr = FakePR([("image.png", None)])
        self.run_review(pr)
        self.assertIn("No reviewable code changes", pr.create_issue_comment.call_args.args[0])
        self.assertTrue(appmod.already_reviewed(REPO, 7, SHA_1))
        self.assertEqual(all_reviews()[0].files_count, 0)

    def test_claim_is_released_even_if_the_review_crashes(self):
        appmod.claim_review(REPO, 7, SHA_1)
        fake_gh = mock.Mock()
        fake_gh.get_repo.side_effect = RuntimeError("GitHub is down")
        with mock.patch.object(appmod, "gh", fake_gh):
            with self.assertRaises(RuntimeError):
                appmod.process_pr_review(REPO, 7, SHA_1)
        self.assertNotIn((REPO, 7, SHA_1), appmod._in_progress)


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
