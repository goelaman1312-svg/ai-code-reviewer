"""Tests for splitting big diffs. No AI is used. Run: python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import review_graph  # noqa: E402
from chunking import split_patch, shorten_patch, MAX_CHUNKS_PER_FILE  # noqa: E402


def make_hunk(start, n_lines):
    lines = [f"@@ -{start},{n_lines} +{start},{n_lines} @@"]
    lines += [f"+line {start + i} = {i}" for i in range(n_lines)]
    return "\n".join(lines)


class SplitPatch(unittest.TestCase):
    def test_small_diff_is_returned_unchanged(self):
        patch = make_hunk(1, 5)
        self.assertEqual(split_patch(patch, 1000), [patch])

    def test_big_diff_is_split_between_hunks(self):
        patch = "\n".join(make_hunk(i * 100, 10) for i in range(6))
        chunks = split_patch(patch, 400)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 400)
            self.assertTrue(chunk.startswith("@@"))  # never starts in the middle of a hunk

    def test_no_line_is_lost_or_repeated(self):
        patch = "\n".join(make_hunk(i * 100, 10) for i in range(6))
        chunks = split_patch(patch, 400)
        self.assertEqual("\n".join(chunks), patch)

    def test_one_huge_hunk_is_cut_by_lines_and_keeps_its_header(self):
        patch = make_hunk(1, 200)
        chunks = split_patch(patch, 500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 500)
            self.assertTrue(chunk.startswith("@@ -1,200 +1,200 @@"))
        body_lines = [l for c in chunks for l in c.split("\n")[1:]]
        self.assertEqual(body_lines, patch.split("\n")[1:])

    def test_one_endless_line_is_cut_by_characters(self):
        patch = "@@ -1,1 +1,1 @@\n+" + "x" * 5000
        chunks = split_patch(patch, 1000)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))
        self.assertGreater(len(chunks), 4)

    def test_shorten_patch(self):
        self.assertEqual(shorten_patch("short", 100), "short")
        long = shorten_patch("y" * 500, 100)
        self.assertTrue(long.startswith("y" * 100))
        self.assertIn("left out", long)


class GraphWithBigFiles(unittest.TestCase):
    def run_graph(self, files):
        prompts = []

        def fake_ask(prompt):
            prompts.append(prompt)
            return "No issues found." if "final review" not in prompt else "SUMMARY"

        with mock.patch.object(review_graph.time, "sleep"):
            graph = review_graph.make_graph(fake_ask)
            result = graph.invoke({"files": files, "findings": [], "summary": ""})
        return prompts, result

    def test_small_file_is_one_call_with_the_plain_prompt(self):
        patch = make_hunk(1, 5)
        prompts, _ = self.run_graph([{"filename": "a.py", "patch": patch}])
        per_file = [p for p in prompts if "Review only this file's diff" in p]
        self.assertEqual(len(per_file), 1)
        self.assertIn(f"File: a.py\n{patch}", per_file[0])
        self.assertNotIn("part 1 of", per_file[0])

    def test_big_file_is_reviewed_in_several_calls(self):
        patch = "\n".join(make_hunk(i * 100, 400) for i in range(3))  # well over the limit
        prompts, _ = self.run_graph([{"filename": "big.py", "patch": patch}])
        per_file = [p for p in prompts if "Review only this file's diff" in p]
        self.assertGreater(len(per_file), 1)
        self.assertIn("part 1 of", per_file[0])

    def test_huge_file_is_capped_and_says_so(self):
        patch = "\n".join(make_hunk(i * 1000, 800) for i in range(20))
        prompts, result = self.run_graph([{"filename": "huge.py", "patch": patch}])
        per_file = [p for p in prompts if "Review only this file's diff" in p]
        self.assertEqual(len(per_file), MAX_CHUNKS_PER_FILE)
        summary_prompt = prompts[-1]
        self.assertIn("were not reviewed", summary_prompt)

    def test_merge_drops_clean_parts(self):
        merged = review_graph.merge_chunk_findings(["No issues found.", "- bug A", "No issues found"])
        self.assertEqual(merged, "- bug A")
        self.assertEqual(review_graph.merge_chunk_findings(["No issues found."] * 2), "No issues found.")


if __name__ == "__main__":
    unittest.main()
