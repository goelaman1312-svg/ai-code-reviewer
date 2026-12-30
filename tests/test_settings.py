"""Tests for the settings file. Run: python -m pytest"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings  # noqa: E402


class DatabaseAddress(unittest.TestCase):
    def test_a_missing_address_gives_a_clear_message(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                settings.database_url()

    def test_the_postgres_driver_is_added(self):
        with mock.patch.dict("os.environ", {"DATABASE_URL": "postgresql://u:p@host/db"}):
            self.assertEqual(settings.database_url(), "postgresql+psycopg://u:p@host/db")


if __name__ == "__main__":
    unittest.main()
