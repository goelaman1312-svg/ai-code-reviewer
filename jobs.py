"""A small job queue stored in the database (table: review_jobs).

Why: a review takes minutes. If the server only remembers the work in memory, a restart
loses it, and many PRs arriving together all hit Gemini at the same moment. With a queue:
  - the webhook only writes a "job" row and answers GitHub at once,
  - ONE worker takes the oldest waiting job, reviews it, and marks it done,
  - a failed job is tried again later (up to MAX_ATTEMPTS),
  - a job left "running" by a crashed server is put back in the queue,
  - a database rule (unique repo + PR + commit) makes a duplicate job impossible.

Job life cycle:   waiting --> running --> done
                     ^           |
                     +-- retry --+--> failed (after MAX_ATTEMPTS)
"""
import logging
import threading
import time
from collections import namedtuple
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from db import SessionLocal, ReviewJob

log = logging.getLogger(__name__)

WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"

MAX_ATTEMPTS = 3              # how many times one job may be tried
RETRY_DELAY_SECONDS = 60      # wait this long (times the attempt number) before a retry
STUCK_AFTER_SECONDS = 30 * 60  # a job "running" longer than this is assumed dead
POLL_SECONDS = 2              # pause after a database problem is this times 5
# With nothing to do, the worker does NOT keep asking the database: a free database
# (Neon) can only rest, and save its monthly hours, if nobody asks it anything.
# A new job wakes the worker at once; this is only the fallback check.
IDLE_CHECK_SECONDS = 30 * 60
KEEP_DONE_JOBS_DAYS = 30      # finished jobs older than this are deleted
CLEANUP_EVERY_SECONDS = 24 * 60 * 60
RECOVERY_EVERY_SECONDS = 60   # how often the worker looks for stuck jobs

Job = namedtuple("Job", "id repo_name pr_number head_sha attempts")

_new_job = threading.Event()  # "a new job has arrived, wake up"


def _now() -> datetime:
    return datetime.utcnow()


def enqueue_job(repo_name: str, pr_number: int, head_sha: str) -> bool:
    """Put a review job in the queue. Returns False if this commit already has a job that
    is waiting or running (so a duplicate is never created)."""
    with SessionLocal() as session:
        session.add(ReviewJob(repo_name=repo_name, pr_number=pr_number, head_sha=head_sha, status=WAITING))
        try:
            session.commit()
            _new_job.set()
            return True
        except IntegrityError:
            session.rollback()  # a job for this exact commit exists already

        # A finished or failed job may be queued again (for example the AI failed last time).
        # The WHERE clause makes this safe: a waiting or running job is never touched.
        result = session.execute(
            update(ReviewJob)
            .where(
                ReviewJob.repo_name == repo_name,
                ReviewJob.pr_number == pr_number,
                ReviewJob.head_sha == head_sha,
                ReviewJob.status.in_([DONE, FAILED]),
            )
            .values(status=WAITING, attempts=0, last_error=None, run_after=_now(),
                    started_at=None, finished_at=None)
        )
        session.commit()
        if result.rowcount == 1:
            _new_job.set()
        return result.rowcount == 1


def seconds_until_next_job() -> float:
    """How long the worker may rest: until a retry is due, at most IDLE_CHECK_SECONDS."""
    with SessionLocal() as session:
        due = session.execute(
            select(func.min(ReviewJob.run_after)).where(ReviewJob.status == WAITING)
        ).scalar()
    if due is None:
        return IDLE_CHECK_SECONDS
    return min(max((due - _now()).total_seconds(), 1), IDLE_CHECK_SECONDS)


def _rest(seconds: float, stop_event) -> None:
    """Wait without touching the database, until a new job, a stop, or the time is up."""
    end = time.monotonic() + seconds
    while not stop_event.is_set() and time.monotonic() < end:
        if _new_job.wait(min(1, max(end - time.monotonic(), 0))):
            return


def claim_next_job():
    """Take the oldest job that is ready. Returns a Job, or None if there is nothing to do.
    The UPDATE only succeeds if the job is still 'waiting', so two workers can never
    take the same job."""
    with SessionLocal() as session:
        now = _now()
        row = session.execute(
            select(ReviewJob)
            .where(ReviewJob.status == WAITING, ReviewJob.run_after <= now)
            .order_by(ReviewJob.id)
            .limit(1)
        ).scalars().first()
        if row is None:
            return None
        job = Job(row.id, row.repo_name, row.pr_number, row.head_sha, row.attempts + 1)
        result = session.execute(
            update(ReviewJob)
            .where(ReviewJob.id == row.id, ReviewJob.status == WAITING)
            .values(status=RUNNING, attempts=ReviewJob.attempts + 1, started_at=now)
        )
        session.commit()
        return job if result.rowcount == 1 else None


def complete_job(job_id: int) -> None:
    with SessionLocal() as session:
        session.execute(
            update(ReviewJob).where(ReviewJob.id == job_id).values(status=DONE, finished_at=_now())
        )
        session.commit()


def fail_job(job_id: int, error, attempts: int) -> None:
    """The review crashed. Try again later, or give up after MAX_ATTEMPTS."""
    give_up = attempts >= MAX_ATTEMPTS
    values = dict(last_error=str(error)[:1000], finished_at=_now())
    if give_up:
        values["status"] = FAILED
    else:
        values["status"] = WAITING
        values["run_after"] = _now() + timedelta(seconds=RETRY_DELAY_SECONDS * attempts)
    with SessionLocal() as session:
        session.execute(update(ReviewJob).where(ReviewJob.id == job_id).values(**values))
        session.commit()


def requeue_stuck_jobs() -> int:
    """If the server died while a job was 'running', nobody will ever finish it.
    Put such jobs back in the queue (or mark them failed if they were tried too often)."""
    cutoff = _now() - timedelta(seconds=STUCK_AFTER_SECONDS)
    stuck = (ReviewJob.status == RUNNING) & (ReviewJob.started_at < cutoff)
    with SessionLocal() as session:
        gave_up = session.execute(
            update(ReviewJob).where(stuck, ReviewJob.attempts >= MAX_ATTEMPTS)
            .values(status=FAILED, last_error="stuck while running", finished_at=_now())
        ).rowcount
        again = session.execute(
            update(ReviewJob).where(stuck, ReviewJob.attempts < MAX_ATTEMPTS)
            .values(status=WAITING, run_after=_now())
        ).rowcount
        session.commit()
        return gave_up + again


def delete_old_jobs() -> int:
    """Finished jobs would pile up forever, so delete the old ones. Only "done" jobs:
    failed ones are kept so the problem can still be looked at. The review history is in
    another table and is not touched."""
    cutoff = _now() - timedelta(days=KEEP_DONE_JOBS_DAYS)
    with SessionLocal() as session:
        deleted = session.execute(
            delete(ReviewJob).where(ReviewJob.status == DONE, ReviewJob.finished_at < cutoff)
        ).rowcount
        session.commit()
        return deleted


def run_one(handler) -> bool:
    """Take one job and run handler(job) on it. Returns True if a job was processed."""
    job = claim_next_job()
    if job is None:
        return False
    try:
        handler(job)
        complete_job(job.id)
    except Exception as e:  # noqa: BLE001 - any crash means "try again later"
        log.error(f"Job {job.id} ({job.repo_name} #{job.pr_number}) failed on try {job.attempts}: {e}")
        fail_job(job.id, e, job.attempts)
    return True


def run_worker(handler, stop_event) -> None:
    """The worker loop: runs until stop_event is set. Only ONE job runs at a time."""
    last_recovery = 0.0
    last_cleanup = None  # None = clean once when the server starts
    while not stop_event.is_set():
        try:
            if time.time() - last_recovery >= RECOVERY_EVERY_SECONDS:
                last_recovery = time.time()
                recovered = requeue_stuck_jobs()
                if recovered:
                    log.warning(f"Put {recovered} stuck job(s) back in the queue")
            if last_cleanup is None or time.time() - last_cleanup >= CLEANUP_EVERY_SECONDS:
                last_cleanup = time.time()
                removed = delete_old_jobs()
                if removed:
                    log.info(f"Deleted {removed} old finished job(s)")
            _new_job.clear()  # before looking, so a job that arrives meanwhile is not missed
            if not run_one(handler):
                _rest(seconds_until_next_job(), stop_event)
        except Exception as e:  # noqa: BLE001 - e.g. the database is briefly down
            log.exception("Worker problem, will keep going")
            stop_event.wait(POLL_SECONDS * 5)
