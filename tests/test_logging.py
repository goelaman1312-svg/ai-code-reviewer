"""Tests for the log format. Run: python -m pytest"""
import logging
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from log_setup import FORMAT, SafeFormatter, hide_secrets  # noqa: E402

FAKE = {"GEMINI_API_KEY": "made-up-key-123456", "DATABASE_URL": "postgresql://me:made-up-pass@host/db"}


@mock.patch.dict("os.environ", FAKE)
class Secrets(unittest.TestCase):
    def test_a_known_key_is_blacked_out(self):
        self.assertEqual(hide_secrets("bad key made-up-key-123456!"), "bad key ***!")

    def test_a_password_in_an_address_is_blacked_out(self):
        text = hide_secrets("cannot reach postgresql+psycopg://me:made-up-pass@host/db")
        self.assertNotIn("made-up-pass", text)
        self.assertIn("host/db", text)

    def test_keys_inside_error_details_are_blacked_out_too(self):
        try:
            raise RuntimeError("rejected made-up-key-123456")
        except RuntimeError:
            record = logging.LogRecord("app", logging.ERROR, "f", 1, "failed", None, sys.exc_info())
        line = SafeFormatter(FORMAT).format(record)
        self.assertIn("ERROR app: failed", line)
        self.assertNotIn("made-up-key-123456", line)


if __name__ == "__main__":
    unittest.main()
