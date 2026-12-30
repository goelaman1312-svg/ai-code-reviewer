"""Tests for reading .reviewer.yml. Run: python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from github import GithubException  # noqa: E402
from repo_config import MAX_FILES_LIMIT, RepoConfig, load_config, parse_config  # noqa: E402


class Parse(unittest.TestCase):
    def test_good_file(self):
        config, problems = parse_config("ignore:\n  - '*.md'\nextra_rules: be strict\nmax_files: 3")
        self.assertEqual((config, problems), (RepoConfig(("*.md",), "be strict", 3), []))

    def test_empty_file_means_normal_settings(self):
        self.assertEqual(parse_config(""), (RepoConfig(), []))

    def test_max_files_cannot_go_above_the_limit(self):
        self.assertEqual(parse_config("max_files: 500")[0].max_files, MAX_FILES_LIMIT)

    def test_one_wrong_setting_keeps_the_good_ones(self):
        config, problems = parse_config("max_files: lots\nignore: ['a.py']\ntypo: 1")
        self.assertEqual((config.ignore, config.max_files), (("a.py",), MAX_FILES_LIMIT))
        self.assertEqual(len(problems), 2)

    def test_patterns(self):
        config = RepoConfig(ignore=("*.md", "docs/", "src/gen_*.py"))
        for path in ("README.md", "a/b/notes.md", "docs/x/y.py", "src/gen_a.py"):
            self.assertTrue(config.is_ignored(path), path)
        for path in ("app.py", "mydocs.py", "lib/gen_a.py"):
            self.assertFalse(config.is_ignored(path), path)


class Load(unittest.TestCase):
    def test_missing_file_is_normal(self):
        repo = mock.Mock()
        repo.get_contents.side_effect = GithubException(404, {}, {})
        self.assertEqual(load_config(repo, "abc"), (RepoConfig(), []))

    def test_github_trouble_is_left_to_the_job_queue(self):
        repo = mock.Mock()
        repo.get_contents.side_effect = GithubException(500, {}, {})
        with self.assertRaises(GithubException):
            load_config(repo, "abc")


if __name__ == "__main__":
    unittest.main()
