from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse
from github import Github, Auth, GithubException
from dotenv import load_dotenv
from db import SessionLocal, Review
import json
import hmac
import hashlib
from google import genai
import time
import threading
import logging
import dashboard
import jobs
from rate_limit import limit_page_visits
import settings
from settings import MAX_INLINE_COMMENTS, MODEL_NAME, QUOTA_PAUSE_SECONDS
from log_setup import setup_logging
from sqlalchemy import func
from review_graph import make_graph, BUG_RULES
from chunking import shorten_patch
from repo_config import CONFIG_FILE, load_config
from findings import (
    AIUnavailable, GEMINI_CONFIG, count_line, most_serious_first, render_comment, render_text,
)

load_dotenv()
setup_logging()
log = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app):
    """Start the review worker when the server starts, stop it when the server stops."""
    stop = threading.Event()
    worker = threading.Thread(target=jobs.run_worker, args=(handle_job, stop), daemon=True, name="review-worker")
    worker.start()
    yield
    stop.set()


app = FastAPI(lifespan=lifespan)

GITHUB_TOKEN = settings.github_token()
GEMINI_API_KEY = settings.gemini_api_key()
WEBHOOK_SECRET = settings.webhook_secret()


def check_required_settings() -> None:
    """Stop at startup, with a clear message, if a required setting is missing.
    Without this the app starts fine and only crashes later, on the first webhook."""
    required = {
        "GITHUB_TOKEN": GITHUB_TOKEN,
        "GEMINI_API_KEY": GEMINI_API_KEY,
        "WEBHOOK_SECRET": WEBHOOK_SECRET,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            "Missing required setting(s): " + ", ".join(missing)
            + ". Add them to your .env file (or the environment) and start again."
        )


check_required_settings()

auth = Auth.Token(GITHUB_TOKEN)
gh = Github(auth=auth)

client = genai.Client(api_key=GEMINI_API_KEY)

# GitHub sends one "pull_request" webhook for many things. These are the ones we review:
#   opened      - a new PR
#   reopened    - a closed PR was opened again
#   synchronize - new commits were pushed to the PR
REVIEW_ACTIONS = {"opened", "reopened", "synchronize"}

# Texts used when the AI could not answer. They are constants so process_pr_review can
# tell a failed review from a real one (a failed review must not count as "done").
# The real reason (for example "the Gemini API key was rejected") is added after them.
AI_UNAVAILABLE_MSG = "The review could not be generated right now."
PART_UNAVAILABLE_MSG = "Could not generate this part of the review."

def already_reviewed(repo_name: str, pr_number: int, head_sha: str) -> bool:
    """True if a finished review of exactly this commit is saved in the database."""
    if not head_sha:
        return False
    try:
        with SessionLocal() as session:
            found = (
                session.query(Review.id)
                .filter(
                    Review.repo_name == repo_name,
                    Review.pr_number == pr_number,
                    Review.head_sha == head_sha,
                )
                .first()
            )
            return found is not None
    except Exception as e:
        # If the database is down we would rather review twice than not at all.
        log.warning(f"Could not check review history, reviewing anyway: {e}")
        return False


def verify_signature(body: bytes, signature_header: str) -> bool:
    if not signature_header:
        return False
    expected = "sha256=" + hmac.new(
        WEBHOOK_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header)


# Gemini's free tier has a limit per minute AND a limit per day.
#   per minute: waiting a bit helps, so we retry.
#   per day:    waiting a bit does NOT help (it resets only the next day), so we stop at once.
# When the daily limit is hit we remember it for a while, so the other files of the same
# review (and the next PRs) fail instantly instead of each one waiting 80 seconds.

# The worker runs one review at a time, but a review makes many AI calls. To stay under
# Gemini's per-minute limit we keep at least this many seconds between two calls.
# A company on a paid plan can lower it (environment variable) without touching the code.
MIN_SECONDS_BETWEEN_CALLS = settings.min_seconds_between_calls()
_call_lock = threading.Lock()
_last_call_time = 0.0


def wait_for_turn() -> None:
    """Sleep just long enough that AI calls are at least MIN_SECONDS_BETWEEN_CALLS apart."""
    global _last_call_time
    with _call_lock:
        wait = _last_call_time + MIN_SECONDS_BETWEEN_CALLS - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_call_time = time.time()
_quota_blocked_until = 0.0


def is_daily_quota_error(error: Exception) -> bool:
    text = str(error).lower()
    return "perday" in text or "per day" in text or "daily" in text


# Why the last AI call failed, in plain words. It is added to the failure message so the
# PR comment and the logs say the true reason (a wrong key looks very different from a
# busy service, and "rate limited" for everything sent us looking in the wrong place).
_last_failure_reason = "unknown"


def describe_ai_error(error: Exception) -> str:
    text = str(error).lower()
    if is_daily_quota_error(error):
        return "the Gemini daily limit is used up"
    if "api key" in text or "api_key" in text or "permission_denied" in text or text[:5] in ("401 ", "403 "):
        return "the Gemini API key was rejected"
    if "not found" in text or text[:5] == "404 ":
        return "the Gemini model was not found"
    if "429" in text or "resource_exhausted" in text or "too many requests" in text:
        return "Gemini is busy (too many requests per minute)"
    return "an unexpected error from Gemini"


def is_permanent_error(reason: str) -> bool:
    """A wrong key or a missing model will not fix itself, so retrying only wastes minutes."""
    return reason in ("the Gemini API key was rejected", "the Gemini model was not found")


def generate_with_retry(prompt: str, config: dict = None):
    """Ask Gemini, retrying short problems. config can force a JSON answer.
    Returns the text, or None if it failed
    (the reason is then in _last_failure_reason)."""
    global _quota_blocked_until, _last_failure_reason
    if time.time() < _quota_blocked_until:
        log.warning("Gemini daily quota is used up: skipping the call (will try again later).")
        _last_failure_reason = "the Gemini daily limit is used up"
        return None
    for attempt in range(3):
        try:
            wait_for_turn()
            return client.models.generate_content(model=MODEL_NAME, contents=prompt, config=config).text
        except Exception as e:
            _last_failure_reason = describe_ai_error(e)
            if is_daily_quota_error(e):
                _quota_blocked_until = time.time() + QUOTA_PAUSE_SECONDS
                log.error(f"Gemini DAILY quota is used up, not retrying: {e}")
                return None
            if is_permanent_error(_last_failure_reason):
                log.error(f"Gemini error, {_last_failure_reason}, not retrying: {e}")
                return None
            log.warning(f"Gemini error (try {attempt + 1}/3, {_last_failure_reason}): {e}")
            if attempt < 2:
                time.sleep(40)
    return None


def get_ai_review(diff_text: str) -> str:
    prompt = f"""You are a senior software engineer doing a code review.
Review the following code diff.
{BUG_RULES}

Keep it concise and use bullet points. If there are no bugs, reply exactly: No issues found.

DIFF:
{diff_text}
"""
    text = generate_with_retry(prompt)
    if text is not None:
        return text
    return f"{AI_UNAVAILABLE_MSG} Reason: {_last_failure_reason}."


def save_review(repo_name, pr_number, head_sha, files_count, review_text):
    """Store a finished review. head_sha is what lets us skip this commit next time."""
    try:
        with SessionLocal() as session:
            session.add(
                Review(
                    repo_name=repo_name,
                    pr_number=pr_number,
                    head_sha=head_sha,
                    files_count=files_count,
                    review_text=review_text,
                )
            )
            session.commit()
        log.info("Review saved to database!")
    except Exception as e:
        log.error(f"Review posted, but saving to database failed: {e}")


def post_review(repo, pr, head_sha: str, title: str, findings: list, notes: list, info: list = ()) -> None:
    """Post one GitHub "review": a short summary on top and one comment on each bug line.
    Findings that cannot be put on a line are listed in the summary, so none is lost.
    notes = parts that could not be reviewed normally. info = extra remarks for the reader."""
    ordered = most_serious_first(findings)
    # The diff we read is the PR's latest one. If someone pushed again meanwhile, the line
    # numbers may not match the commit of this job, so we do not attach comments to lines.
    lines_match = pr.head.sha == head_sha
    inline = [f for f in ordered if f.line and lines_match][:MAX_INLINE_COMMENTS]
    comments = [{"path": f.file, "line": f.line, "side": "RIGHT", "body": render_comment(f)} for f in inline]

    def body(in_summary: list) -> str:
        parts = [title]
        if ordered:
            parts.append(count_line(ordered))
        elif not notes:
            parts.append("No issues found.")
        if in_summary:
            parts.append(render_text(in_summary))
        return "\n\n".join(parts + notes + list(info))

    commit = repo.get_commit(head_sha)
    others = [f for f in ordered if f not in inline]
    try:
        pr.create_review(commit=commit, body=body(others), event="COMMENT", comments=comments)
    except GithubException as e:
        if e.status != 422 or not comments:
            raise  # the job queue will retry
        # One line GitHub does not accept rejects the WHOLE review, so post everything on top.
        log.warning(f"GitHub rejected the line comments, posting them in the summary instead: {e}")
        pr.create_review(commit=commit, body=body(ordered), event="COMMENT", comments=[])


def process_pr_review(repo_name: str, pr_number: int, head_sha: str):
    """Review one PR commit and post the result. If it raises, the job queue retries it."""
    repo = gh.get_repo(repo_name)
    pr = repo.get_pull(pr_number)
    short_sha = head_sha[:7] if head_sha else "unknown"

    # The repository's own settings, as they are in the commit we review.
    config, config_problems = load_config(repo, head_sha)
    info = [f"_Note: problem in `{CONFIG_FILE}`: {p}._" for p in config_problems]

    files, ignored = [], 0
    for f in pr.get_files():
        if not f.patch:
            continue
        if config.is_ignored(f.filename):
            ignored += 1
        else:
            files.append({"filename": f.filename, "patch": f.patch})
    if ignored:
        info.append(f"_Note: {ignored} file(s) skipped because of `{CONFIG_FILE}`._")

    if not files:
        message = "\n\n".join(["No reviewable code changes found in this PR."] + info)
        pr.create_issue_comment(message)
        # Remember it, otherwise every push would post this same comment again.
        save_review(repo_name, pr_number, head_sha, 0, message)
        return

    files_count = len(files)
    files = files[:config.max_files]

    # Count how many AI calls failed, so a half-failed review is not saved as "done".
    failed_calls = []

    def ask(prompt: str) -> str:
        text = ask_gemini(prompt)
        if text.startswith(PART_UNAVAILABLE_MSG):
            failed_calls.append(prompt)
        return text

    def ask_json(prompt: str) -> str:
        try:
            return ask_gemini_json(prompt)
        except AIUnavailable:
            failed_calls.append(prompt)
            raise

    log.info(f"Reviewing {len(files)} file(s) with LangGraph...")
    result = None  # stays None if the graph crashes
    try:
        graph = make_graph(ask, ask_json, pause_seconds=0, extra_rules=config.extra_rules)
        result = graph.invoke({"files": files, "findings": [], "summary": ""})
        review = result["summary"]  # the plain text version, saved in the database
    except Exception as e:
        log.exception("Graph failed, falling back to single prompt")
        diff_text = "".join(f"File: {x['filename']}\n{shorten_patch(x['patch'], 8000)}\n\n" for x in files)
        review = get_ai_review(diff_text)
        if review.startswith(AI_UNAVAILABLE_MSG):
            failed_calls.append(diff_text)

    if files_count > len(files):
        info.append(f"_Note: only the first {len(files)} of {files_count} files were reviewed._")
    review = "\n\n".join([review] + info)

    title = f"### 🤖 AI Code Review (commit `{short_sha}`)"
    if result is None:  # plain text fallback: there are no findings to put on lines
        pr.create_issue_comment(f"{title}\n\n{review}")
    else:
        post_review(repo, pr, head_sha, title, result["findings"], result["notes"], info)

    # A review where the AI failed is posted but NOT remembered under this commit,
    # so the next event for the same commit (for example a reopen) can try again.
    remembered_sha = None if failed_calls else head_sha
    save_review(repo_name, pr_number, remembered_sha, files_count, review)


def handle_job(job) -> None:
    """What the worker does with one job from the queue."""
    process_pr_review(job.repo_name, job.pr_number, job.head_sha)


def ask_gemini(prompt: str) -> str:
    text = generate_with_retry(prompt)
    if text is not None:
        return text
    return f"{PART_UNAVAILABLE_MSG} Reason: {_last_failure_reason}."


def ask_gemini_json(prompt: str) -> str:
    """Like ask_gemini, but the answer must be the JSON form described in findings.py."""
    text = generate_with_retry(prompt, GEMINI_CONFIG)
    if text is None:
        raise AIUnavailable(f"{PART_UNAVAILABLE_MSG} Reason: {_last_failure_reason}.")
    return text


@app.post("/webhook")
async def handle_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")

    if not verify_signature(body, signature):
        raise HTTPException(status_code=403, detail="Invalid signature")

    payload = json.loads(body)
    action = payload.get("action")

    if action not in REVIEW_ACTIONS:
        return {"status": "ok"}  # labeled, closed, edited... nothing to review

    repo_name = payload["repository"]["full_name"]
    pr_number = payload["pull_request"]["number"]
    head_sha = payload["pull_request"]["head"]["sha"]  # the commit this event is about

    if already_reviewed(repo_name, pr_number, head_sha):
        log.info(f"Skipping {repo_name} #{pr_number} ({action}): commit {head_sha[:7]} already reviewed")
        return {"status": "skipped", "reason": "this commit was already reviewed"}

    try:
        queued = jobs.enqueue_job(repo_name, pr_number, head_sha)
    except Exception as e:
        # We cannot write the job down, so the review would be lost. Tell GitHub it failed.
        log.error(f"Could not queue {repo_name} #{pr_number}: {e}")
        raise HTTPException(status_code=503, detail="Could not queue the review, try again")
    if not queued:
        log.info(f"Skipping {repo_name} #{pr_number} ({action}): commit {head_sha[:7]} is already queued or running")
        return {"status": "skipped", "reason": "a review of this commit is already queued or running"}

    log.info(f"Queued review of {repo_name} #{pr_number} ({action}), commit {head_sha[:7]}")
    return {"status": "queued"}


@app.get("/dashboard", response_class=HTMLResponse, dependencies=[Depends(limit_page_visits)])
def show_dashboard():
    return dashboard.render(dashboard.collect_data())


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    """For the wake-up ping. It must not touch the database, so the database can rest."""
    return {"status": "ok"}


@app.get("/stats", dependencies=[Depends(limit_page_visits)])
def stats():
    with SessionLocal() as session:
        total = session.query(func.count(Review.id)).scalar()
        files = session.query(func.coalesce(func.sum(Review.files_count), 0)).scalar()
        latest = (
            session.query(Review)
            .order_by(Review.created_at.desc())
            .limit(5)
            .all()
        )
        return {
            "total_reviews": total,
            "total_files_reviewed": int(files),
            "latest": [
                {
                    "repo": r.repo_name,
                    "pr": r.pr_number,
                    "files": r.files_count,
                    "at": r.created_at.isoformat(),
                }
                for r in latest
            ],
        }