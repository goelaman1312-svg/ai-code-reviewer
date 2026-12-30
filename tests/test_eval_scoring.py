"""Tests for the scoring maths of the evaluation. No AI is used. Run: python -m pytest"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))

from run_eval import parse_json, score, validate_judgment, wrap_as_patch  # noqa: E402


def case(label, bugs, found, findings, **extra):
    """One finished evaluation case. findings = the bug id each finding matched (or None)."""
    return {
        "label": label,
        "bugs": [{"id": b, "category": "logic", "severity": "high"} for b in bugs],
        "bug_found": {b: b in found for b in bugs},
        "findings": [{"matches_bug_id": m} for m in findings],
        **extra,
    }


class Score(unittest.TestCase):
    def test_recall_precision_and_false_alarms(self):
        result = score([
            case("buggy", ["b1", "b2"], found=["b1"], findings=["b1", None]),
            case("clean", [], found=[], findings=[None]),
            case("clean", [], found=[], findings=[]),
        ])
        self.assertEqual(result["recall"], 1 / 2)               # found 1 of 2 real bugs
        self.assertEqual(result["precision"], 1 / 3)            # 1 of 3 findings was real
        self.assertEqual(result["false_positive_rate"], 1 / 2)  # 1 of 2 clean files flagged

    def test_a_failed_case_is_left_out_not_counted_as_a_miss(self):
        result = score([case("buggy", ["b1"], found=["b1"], findings=["b1"]), {"error": "Gemini failed"}])
        self.assertEqual((result["recall"], result["bugs_total"]), (1.0, 1))

    def test_nothing_to_divide_by_gives_none(self):
        result = score([])
        self.assertIsNone(result["recall"])
        self.assertIsNone(result["precision"])
        self.assertIsNone(result["false_positive_rate"])

    def test_bugs_across_files_are_counted_separately(self):
        result = score([case("buggy", ["b1"], found=[], findings=[], n_files=2)])
        self.assertEqual(result["by_scope"], {"multi_file": {"found": 0, "total": 1}})


class Helpers(unittest.TestCase):
    def test_a_file_is_wrapped_like_a_github_patch(self):
        self.assertEqual(wrap_as_patch("a\nb\n"), "@@ -0,0 +1,2 @@\n+a\n+b")

    def test_judge_answer_inside_a_code_fence_is_read(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})

    def test_judge_must_rate_every_bug(self):
        with self.assertRaises(ValueError):
            validate_judgment({"bugs": [], "findings": []}, ["b1"])

    def test_judge_cannot_invent_a_bug_id(self):
        answer = {"bugs": [{"id": "b1", "found": True}], "findings": [{"matches_bug_id": "b9"}]}
        with self.assertRaises(ValueError):
            validate_judgment(answer, ["b1"])


if __name__ == "__main__":
    unittest.main()
