"""Limit how often the PUBLIC pages (/dashboard and /stats) can be opened.

Two limits, both "per minute":
  - per visitor, so one person cannot hog the pages,
  - for everyone together. A visitor's address comes from a header that can be faked, so
    this second limit is what really protects the database.

GitHub's webhook is deliberately NOT limited here: it is already protected by its
signature, and dropping one would lose a review.

The counts are kept in memory, which is enough for one server.
"""
import threading
import time
from collections import deque

from fastapi import HTTPException, Request

from settings import PAGE_LIMIT_PER_VISITOR, PAGE_LIMIT_TOTAL

WINDOW_SECONDS = 60


class RateLimiter:
    def __init__(self, per_visitor: int, total: int):
        self.per_visitor, self.total = per_visitor, total
        self.hits = deque()  # (time, visitor) of the allowed visits in the last minute
        self.lock = threading.Lock()

    def seconds_to_wait(self, visitor: str, now: float) -> int:
        """0 = allowed (and counted). Otherwise how long the visitor should wait."""
        with self.lock:
            while self.hits and self.hits[0][0] <= now - WINDOW_SECONDS:
                self.hits.popleft()  # older than a minute: forget it
            own = [at for at, who in self.hits if who == visitor]
            if len(own) >= self.per_visitor:
                return int(own[0] + WINDOW_SECONDS - now) + 1
            if len(self.hits) >= self.total:
                return int(self.hits[0][0] + WINDOW_SECONDS - now) + 1
            self.hits.append((now, visitor))
            return 0


limiter = RateLimiter(PAGE_LIMIT_PER_VISITOR, PAGE_LIMIT_TOTAL)


def visitor_address(request: Request) -> str:
    """Render puts a proxy in front of the app, so the real address is in a header."""
    forwarded = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    return first or (request.client.host if request.client else "unknown")


def limit_page_visits(request: Request) -> None:
    wait = limiter.seconds_to_wait(visitor_address(request), time.monotonic())
    if wait:
        raise HTTPException(status_code=429, detail=f"Too many requests. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})
