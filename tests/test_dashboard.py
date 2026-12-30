"""Tests for the dashboard page. Run: python -m pytest"""
import unittest

from test_webhook import Base, SHA_1, jobs, save_old_review  # sets up the fake settings

from db import Review, SessionLocal


class Dashboard(Base):
    def test_empty_database_still_shows_a_page(self):
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn("No reviews yet", response.text)

    def test_counts_and_latest_reviews_are_shown(self):
        save_old_review(SHA_1, pr_number=42)
        jobs.enqueue_job("owner/repo", 43, SHA_1)
        page = self.client.get("/dashboard").text
        self.assertIn("<b>1</b>reviews", page)
        self.assertIn("<b>1</b>waiting", page)
        self.assertIn("#42", page)

    def test_review_text_is_private_and_names_are_escaped(self):
        with SessionLocal() as session:
            session.add(Review(repo_name="<script>x</script>", pr_number=1, files_count=1, review_text="SECRET CODE"))
            session.commit()
        page = self.client.get("/dashboard").text
        self.assertNotIn("SECRET CODE", page)
        self.assertNotIn("<script>", page)


if __name__ == "__main__":
    unittest.main()
