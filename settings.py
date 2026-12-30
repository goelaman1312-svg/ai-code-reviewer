"""All the app's settings in one place.

Two kinds:
  1. LIMITS: ordinary numbers. Change them here.
  2. SECRETS and addresses: never written in the code. They come from environment variables
     (the .env file on a laptop, the Environment page on Render).

The second kind is read by a function, when it is needed, not when this file is imported.
That way the tests can put in fake values first and never touch the real ones.
"""
import os

# ---------- limits ----------
MODEL_NAME = "gemini-3.1-flash-lite"
MAX_FILES_PER_REVIEW = 8        # free Gemini limit
MAX_INLINE_COMMENTS = 20        # more than this goes into the summary
MAX_CHUNK_CHARS = 12000         # biggest piece of a diff sent in one AI call
MAX_CHUNKS_PER_FILE = 5
OVERVIEW_CHARS_PER_FILE = 6000  # per file, when the AI sees all files at once
QUOTA_PAUSE_SECONDS = 3600      # how long to stop calling Gemini after the daily limit
PAGE_LIMIT_PER_VISITOR = 30     # visits per minute to /dashboard and /stats
PAGE_LIMIT_TOTAL = 120          # the same, for all visitors together


# ---------- secrets and addresses ----------
def github_token():
    return os.getenv("GITHUB_TOKEN")


def gemini_api_key():
    return os.getenv("GEMINI_API_KEY")


def webhook_secret():
    return os.getenv("WEBHOOK_SECRET")


def min_seconds_between_calls() -> float:
    return float(os.getenv("GEMINI_MIN_SECONDS_BETWEEN_CALLS", "13"))


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "Missing required setting: DATABASE_URL. "
            "Add it to your .env file (or the environment) and start again."
        )
    # Tell SQLAlchemy to use the psycopg driver.
    return url.replace("postgresql://", "postgresql+psycopg://", 1)
