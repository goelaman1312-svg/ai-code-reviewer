import time
from typing import TypedDict, List
from langgraph.graph import StateGraph, START, END
from chunking import split_patch, shorten_patch, MAX_CHUNKS_PER_FILE
from diff_lines import commentable_lines, number_patch
from findings import AIUnavailable, ask_for_findings, render_text


# One shared definition of what is worth reporting. Generic advice ("add validation",
# "add error handling") made most findings noise, which hurt precision.
BUG_RULES = """Report ONLY definite bugs. A definite bug is one of these:
- code that crashes or raises an error on input it is meant to handle
- code that returns a wrong result
- a real security vulnerability (injection, hardcoded secrets or credentials such as passwords,
  API keys and tokens written in the source, unsafe deserialization, path traversal, weak hashing
  of passwords, predictable tokens, secrets in logs, and similar)
- a resource leak, or a race condition in code that is stated to run concurrently

For every bug, name the line and state the exact input or situation in which it goes wrong.

Do NOT report any of these: missing input validation, missing error handling or logging,
missing tests, style or naming, performance, floating-point precision for money, retry or
backoff tuning, theoretical timing attacks on ordinary string comparison, "could be more
robust", misuse by some caller you cannot see, or anything that depends on code that is not shown. Do not invent vulnerabilities that do not apply
(for example XSS when no HTML is produced). If you are not sure it is a real bug, leave it out."""


class ReviewState(TypedDict):
    files: List[dict]
    findings: list  # Finding objects (see findings.py)
    notes: List[str]  # things that could not be turned into findings
    summary: str


# Added to prompts that expect the filled-in form.
ANSWER_RULES = """Each line of the diff starts with its line number, then "|". For "line" use that number.
Lines without a number were removed. If there are no bugs, return an empty list."""


def is_clean(text: str) -> bool:
    return text.strip().rstrip(".").lower() in ("no issues found", "no cross-file issues found")


def review_prompt(intro: str, answer_rules: str, code: str) -> str:
    return f"""{intro}
{BUG_RULES}

{answer_rules}

{code}"""


def make_graph(ask_ai, ask_json, pause_seconds=13, extra_rules=""):
    # ask_ai(prompt) returns plain text. ask_json(prompt) returns JSON text in the shape of
    # findings.RESPONSE_SCHEMA, or raises AIUnavailable.
    # pause_seconds: wait after each AI call. The evaluation script keeps the default;
    # the app passes 0 because it spaces the calls itself (see wait_for_turn in app.py).
    def paused(ask):
        def call(prompt):
            try:
                return ask(prompt)
            finally:
                time.sleep(pause_seconds)
        return call

    text_ai, json_ai = paused(ask_ai), paused(ask_json)
    # extra_rules comes from the repository's .reviewer.yml file.
    owner_rules = f"\n\nThe repository owner also asks you to report these:\n{extra_rules}" if extra_rules else ""

    def get_findings(intro, code, allowed, label):
        """One review question. Gives back (findings, notes)."""
        try:
            found = ask_for_findings(json_ai, review_prompt(intro, ANSWER_RULES + owner_rules, code), allowed)
        except AIUnavailable as e:
            return [], [f"**{label}**: {e}"]
        if found is not None:
            return found, []
        # The form was unreadable twice: ask for a normal text review so nothing is lost.
        rules = "List each bug as one short bullet. If there are none, reply exactly: No issues found."
        text = text_ai(review_prompt(intro, rules + owner_rules, code))
        return [], [] if is_clean(text) else [f"**{label}**\n{text}"]

    def review_files(state: ReviewState):
        findings, notes = [], []
        for f in state["files"]:
            name = f["filename"]
            allowed = {name: commentable_lines(f["patch"])}
            # Numbers are added BEFORE cutting, so every piece keeps the right numbers.
            chunks = split_patch(number_patch(f["patch"]))
            skipped = len(chunks) - MAX_CHUNKS_PER_FILE
            chunks = chunks[:MAX_CHUNKS_PER_FILE]
            for i, chunk in enumerate(chunks, start=1):
                part = f" (part {i} of {len(chunks)}, the diff of this file was split because it is large)" if len(chunks) > 1 else ""
                new_findings, new_notes = get_findings(
                    "You are a senior software engineer. Review only this file's diff.",
                    f"File: {name}{part}\n{chunk}", allowed, name)
                findings += new_findings
                notes += new_notes
            if skipped > 0:
                notes.append(f"**{name}**: {skipped} more part(s) of this very large file were not reviewed.")
        return {"findings": findings, "notes": notes}

    def cross_file_check(state: ReviewState):
        # The per-file step cannot see other files, so it misses bugs that only
        # show up when two files are read together (wrong arguments, wrong return type...).
        joined = "\n\n".join(
            f"File: {f['filename']}\n{shorten_patch(number_patch(f['patch']))}" for f in state["files"])
        intro = """You are a senior software engineer. Below are ALL the files changed in one pull request.
Look ONLY for bugs that appear because of how these files interact, for example:
- a function called with the wrong number, order or type of arguments
- a return value used as if it had a different type or shape than the function returns
- a name imported or called that is not defined in the other file
- a value from one file used in another in a different unit, case or numbering base than the
  first file documents (for example milliseconds passed where seconds are expected)
- a result that can be None or empty, used by the other file without a check
Do NOT repeat problems inside a single file.
Only report a problem if you can name the exact line and what goes wrong there."""
        allowed = {f["filename"]: commentable_lines(f["patch"]) for f in state["files"]}
        found, notes = get_findings(intro, joined, allowed, "Cross-file check")
        # Do not report the same line twice.
        taken = {(x.file, x.line) for x in state["findings"] if x.line}
        found = [x for x in found if (x.file, x.line) not in taken]
        return {"findings": state["findings"] + found, "notes": state["notes"] + notes}

    def needs_cross_file(state: ReviewState):
        return "cross_file_check" if len(state["files"]) > 1 else "summarize"

    def summarize(state: ReviewState):
        # Plain code, no AI call: it cannot invent problems.
        parts = []
        if state["findings"]:
            parts.append(render_text(state["findings"]))
        elif not state["notes"]:
            parts.append("No issues found.")
        return {"summary": "\n\n".join(parts + state["notes"])}

    g = StateGraph(ReviewState)
    g.add_node("review_files", review_files)
    g.add_node("cross_file_check", cross_file_check)
    g.add_node("summarize", summarize)
    g.add_edge(START, "review_files")
    g.add_conditional_edges("review_files", needs_cross_file, ["cross_file_check", "summarize"])
    g.add_edge("cross_file_check", "summarize")
    g.add_edge("summarize", END)
    return g.compile()
