"""Tests for line numbers in diffs. Run: python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chunking import split_patch  # noqa: E402
from diff_lines import commentable_lines, number_patch  # noqa: E402

PATCH = "\n".join([
    "@@ -10,3 +12,4 @@ def total(items):",
    " a = 1",
    "-b = 2",
    "+b = 3",
    "+c = 4",
    " d = 5",
])


class LineNumbers(unittest.TestCase):
    def test_counting_starts_at_the_new_file_number(self):
        self.assertEqual(commentable_lines(PATCH), {12, 13, 14, 15})

    def test_numbers_are_written_in_front_of_lines(self):
        self.assertEqual(number_patch(PATCH).split("\n"), [
            "@@ -10,3 +12,4 @@ def total(items):",
            "   12 |  a = 1",
            "      | -b = 2",
            "   13 | +b = 3",
            "   14 | +c = 4",
            "   15 |  d = 5",
        ])

    def test_each_hunk_starts_again_from_its_own_header(self):
        patch = PATCH + "\n@@ -40,1 +50,2 @@\n e\n+f"
        patch = patch.replace("\n e\n", "\n  e = 6\n")
        self.assertEqual(commentable_lines(patch), {12, 13, 14, 15, 50, 51})

    def test_new_file_and_header_without_a_count(self):
        self.assertEqual(commentable_lines("@@ -0,0 +1 @@\n+only line"), {1})

    def test_no_newline_note_is_not_counted(self):
        patch = "@@ -1 +1,2 @@\n-a\n\\ No newline at end of file\n+a\n+b\n"
        self.assertEqual(commentable_lines(patch), {1, 2})

    def test_deleted_file_has_no_commentable_lines(self):
        self.assertEqual(commentable_lines("@@ -1,2 +0,0 @@\n-a\n-b"), set())

    def test_numbers_stay_correct_after_a_big_patch_is_split(self):
        patch = "@@ -0,0 +1,200 @@\n" + "\n".join(f"+value_{i} = {i}" for i in range(1, 201))
        chunks = split_patch(number_patch(patch), 500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            for line in chunk.split("\n")[1:]:
                number, code = line.split(" | ")
                self.assertEqual(code, f"+value_{int(number)} = {int(number)}")


if __name__ == "__main__":
    unittest.main()
