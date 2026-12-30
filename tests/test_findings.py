"""Tests for the AI's filled-in forms. No AI is used. Run: python -m unittest discover -s tests -v"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from findings import AIUnavailable, Finding, ask_for_findings, parse_findings, render_text  # noqa: E402

ALLOWED = {"a.py": {12, 13}}


def answer(**changes):
    item = {"file": "a.py", "line": 13, "severity": "High", "problem": "crashes", "fix": "check it"}
    item.update(changes)
    return json.dumps([item])


class Parse(unittest.TestCase):
    def test_good_answer(self):
        self.assertEqual(parse_findings(answer(), ALLOWED),
                         [Finding("a.py", 13, "High", "crashes", "check it")])

    def test_invented_line_keeps_the_bug_without_a_line(self):
        self.assertIsNone(parse_findings(answer(line=500), ALLOWED)[0].line)

    def test_unknown_file_keeps_the_bug_without_a_line(self):
        two_files = {"a.py": {13}, "b.py": {1}}
        self.assertIsNone(parse_findings(answer(file="other.py"), two_files)[0].line)

    def test_with_one_file_a_misspelled_name_is_corrected(self):
        self.assertEqual(parse_findings(answer(file="./a.py"), ALLOWED)[0].file, "a.py")

    def test_unknown_severity_becomes_medium(self):
        self.assertEqual(parse_findings(answer(severity="urgent"), ALLOWED)[0].severity, "Medium")

    def test_empty_list_means_no_bugs(self):
        self.assertEqual(parse_findings("[]", ALLOWED), [])

    def test_broken_answers_are_none_not_no_bugs(self):
        for text in ("Looks good!", '{"file": "a.py"}', '[{"file": "a.py"}]', None):
            self.assertIsNone(parse_findings(text, ALLOWED), text)


class Ask(unittest.TestCase):
    def run_with(self, *answers):
        replies = list(answers)
        self.calls = 0

        def fake_ai(prompt):
            self.calls += 1
            return replies.pop(0)

        return ask_for_findings(fake_ai, "prompt", ALLOWED)

    def test_broken_answer_is_asked_again_once(self):
        self.assertEqual(len(self.run_with("oops", answer())), 1)
        self.assertEqual(self.calls, 2)

    def test_gives_up_after_two_broken_answers(self):
        self.assertIsNone(self.run_with("oops", "oops"))
        self.assertEqual(self.calls, 2)

    def test_unreachable_ai_is_not_asked_again(self):
        def down(prompt):
            raise AIUnavailable("down")

        with self.assertRaises(AIUnavailable):
            ask_for_findings(down, "prompt", ALLOWED)


class Render(unittest.TestCase):
    def test_most_serious_first_and_missing_line(self):
        text = render_text([Finding("a.py", None, "Low", "small"), Finding("a.py", 13, "High", "big", "x")])
        self.assertEqual(text, "- **High** `a.py` line 13: big Fix: x\n- **Low** `a.py`: small")

    def test_no_findings(self):
        self.assertEqual(render_text([]), "No issues found.")


if __name__ == "__main__":
    unittest.main()
