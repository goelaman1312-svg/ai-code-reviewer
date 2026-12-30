"""Tests for the limit on public pages. Run: python -m pytest"""
import unittest
from unittest import mock

from test_webhook import Base, post_event  # sets up the fake settings

import rate_limit


class Counting(unittest.TestCase):
    def test_one_visitor_is_stopped_and_allowed_again_after_a_minute(self):
        limiter = rate_limit.RateLimiter(per_visitor=2, total=10)
        self.assertEqual(limiter.seconds_to_wait("a", 0), 0)
        self.assertEqual(limiter.seconds_to_wait("a", 1), 0)
        self.assertGreater(limiter.seconds_to_wait("a", 2), 0)
        self.assertEqual(limiter.seconds_to_wait("b", 2), 0)  # others are not affected
        self.assertEqual(limiter.seconds_to_wait("a", 61), 0)

    def test_the_total_limit_holds_even_with_many_addresses(self):
        limiter = rate_limit.RateLimiter(per_visitor=2, total=3)
        answers = [limiter.seconds_to_wait(f"visitor-{i}", 0) for i in range(5)]
        self.assertEqual([a == 0 for a in answers], [True, True, True, False, False])


class Pages(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(rate_limit, "limiter", rate_limit.RateLimiter(1, 10))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_pages_say_slow_down(self):
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        response = self.client.get("/stats")
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response.headers)

    def test_github_messages_are_never_limited(self):
        for number in range(5):
            self.assertEqual(post_event(self.client, "opened", pr_number=number).status_code, 200)


if __name__ == "__main__":
    unittest.main()
