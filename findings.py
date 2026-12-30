"""A "finding" is one bug the AI found, as a filled-in form instead of a paragraph.

We ask Gemini to answer in JSON (a strict text format that code can read), then we CHECK
the answer before trusting it: AI models sometimes break the format or invent line numbers.
"""
import json
import logging
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

SEVERITIES = ("High", "Medium", "Low")


class AIUnavailable(Exception):
    """The AI could not be reached at all (different from a badly formatted answer)."""

# The blank form. Gemini is told to answer with a list of these.
RESPONSE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "file": {"type": "STRING"},
            "line": {"type": "INTEGER"},
            "severity": {"type": "STRING", "enum": list(SEVERITIES)},
            "problem": {"type": "STRING"},
            "fix": {"type": "STRING"},
        },
        "required": ["file", "line", "severity", "problem", "fix"],
    },
}

# Passed to Gemini as "config" to force a JSON answer of that shape.
GEMINI_CONFIG = {"response_mime_type": "application/json", "response_schema": RESPONSE_SCHEMA}


@dataclass
class Finding:
    file: str
    line: Optional[int]  # None = we could not trust the line, so it goes in the summary
    severity: str
    problem: str
    fix: str = ""


def parse_findings(text: str, allowed_lines: dict) -> Optional[list]:
    """Turn the AI answer into a list of Finding. allowed_lines is {file name: set of line
    numbers that are in the diff}.

    Returns None if the answer is broken. An empty list means "no bugs", which is very
    different, so the two must never be mixed up."""
    try:
        items = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(items, list):
        return None

    findings = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name, problem = item.get("file"), item.get("problem")
        if not isinstance(name, str) or not isinstance(problem, str) or not problem.strip():
            continue
        if len(allowed_lines) == 1:
            name = next(iter(allowed_lines))  # only one file was shown, so it must be that one

        line = item.get("line")
        if type(line) is not int or line not in allowed_lines.get(name, set()):
            line = None  # invented or missing line: keep the bug, but not as a line comment

        severity = str(item.get("severity", "")).capitalize()
        if severity not in SEVERITIES:
            severity = "Medium"

        findings.append(Finding(name, line, severity, problem.strip(), str(item.get("fix") or "").strip()))

    if items and not findings:
        return None  # the AI said something, but nothing in it was usable
    return findings


def ask_for_findings(ask_json, prompt: str, allowed_lines: dict) -> Optional[list]:
    """Ask the AI, and ask once more if the answer is broken.

    ask_json(prompt) returns the answer text, and raises AIUnavailable if the AI could not
    be reached (it already retried, so we do not ask again).
    Returns None if both answers were unreadable; the caller then does a plain text review,
    so a review is never lost."""
    for _ in range(2):
        text = ask_json(prompt)
        findings = parse_findings(text, allowed_lines)
        if findings is not None:
            return findings
        log.warning("The AI answer was not in the expected format.")
    return None


def most_serious_first(findings: list) -> list:
    return sorted(findings, key=lambda f: SEVERITIES.index(f.severity))


def count_line(findings: list) -> str:
    """For example: "3 issue(s) found: 1 High, 2 Low." Counted by code, so always right."""
    counts = [(sum(f.severity == s for f in findings), s) for s in SEVERITIES]
    return f"**{len(findings)} issue(s) found:** " + ", ".join(f"{n} {s}" for n, s in counts if n) + "."


def render_comment(finding: Finding) -> str:
    """The text of one comment that sits next to a line of code."""
    fix = f"\n\n**Fix:** {finding.fix}" if finding.fix else ""
    return f"**{finding.severity}:** {finding.problem}{fix}"


def render_text(findings: list) -> str:
    """The findings as plain text, most serious first. Used for the summary comment and,
    later, by the evaluation script."""
    if not findings:
        return "No issues found."
    lines = []
    for f in most_serious_first(findings):
        where = f"`{f.file}` line {f.line}" if f.line else f"`{f.file}`"
        fix = f" Fix: {f.fix}" if f.fix else ""
        lines.append(f"- **{f.severity}** {where}: {f.problem}{fix}")
    return "\n".join(lines)
