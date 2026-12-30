import time
from typing import TypedDict, List
from langgraph.graph import StateGraph, START, END
from chunking import split_patch, shorten_patch, MAX_CHUNKS_PER_FILE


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
    findings: List[str]
    summary: str


def merge_chunk_findings(texts):
    """Combine the answers for the pieces of one file. Pieces with no bugs are dropped."""
    real = [t for t in texts if t.strip().rstrip(".").lower() != "no issues found"]
    return "\n".join(real) if real else "No issues found."


def make_graph(ask_ai, pause_seconds=13):
    # pause_seconds: wait after each AI call. The evaluation script keeps the default;
    # the app passes 0 because it spaces the calls itself (see wait_for_turn in app.py).
    def review_files(state: ReviewState):
        findings = []
        for f in state["files"]:
            # A big diff is cut into pieces (a small one stays as one piece, unchanged).
            chunks = split_patch(f["patch"])
            skipped = len(chunks) - MAX_CHUNKS_PER_FILE
            chunks = chunks[:MAX_CHUNKS_PER_FILE]
            texts = []
            for i, chunk in enumerate(chunks, start=1):
                part = f" (part {i} of {len(chunks)}, the diff of this file was split because it is large)" if len(chunks) > 1 else ""
                prompt = f"""You are a senior software engineer. Review only this file's diff.
{BUG_RULES}

List each bug as one short bullet. If there are none, reply exactly: No issues found.

File: {f['filename']}{part}
{chunk}"""
                texts.append(ask_ai(prompt))
                time.sleep(pause_seconds)
            text = merge_chunk_findings(texts)
            if skipped > 0:
                text += f"\n(Note: {skipped} more part(s) of this very large file were not reviewed.)"
            findings.append(f"**{f['filename']}**\n{text}")
        return {"findings": findings}

    def cross_file_check(state: ReviewState):
        # The per-file step cannot see other files, so it misses bugs that only
        # show up when two files are read together (wrong arguments, wrong return type...).
        joined = "\n\n".join(f"File: {f['filename']}\n{shorten_patch(f['patch'])}" for f in state["files"])
        prompt = f"""You are a senior software engineer. Below are ALL the files changed in one pull request.
Look ONLY for bugs that appear because of how these files interact, for example:
- a function called with the wrong number, order or type of arguments
- a return value used as if it had a different type or shape than the function returns
- a name imported or called that is not defined in the other file
- a value from one file used in another in a different unit, case or numbering base than the
  first file documents (for example milliseconds passed where seconds are expected)
- a result that can be None or empty, used by the other file without a check
Do NOT repeat problems inside a single file.
{BUG_RULES}
Only report a problem if you can name the exact line and what goes wrong there.
If there are none, reply exactly: No cross-file issues found.

{joined}"""
        text = ask_ai(prompt)
        time.sleep(pause_seconds)
        if "no cross-file issues found" in text.lower():
            return {}
        return {"findings": state["findings"] + [f"**Cross-file check**\n{text}"]}

    def needs_cross_file(state: ReviewState):
        return "cross_file_check" if len(state["files"]) > 1 else "summarize"

    def summarize(state: ReviewState):
        joined = "\n\n".join(state["findings"])
        prompt = f"""Below are findings from a code review.
Write the final review: start with a one-line overall verdict, then group the issues
under High, Medium and Low severity. Keep it concise.

Rules:
- Use ONLY the issues listed below. Do not add new issues, advice or suggestions of your own.
- Ignore entries that say "No issues found".
- Leave out any severity heading that has no issues; do not write "None".
- Merge duplicate entries about the same problem into one bullet.
- If no real issues are listed, reply exactly: No issues found.

{joined}"""
        return {"summary": ask_ai(prompt)}

    g = StateGraph(ReviewState)
    g.add_node("review_files", review_files)
    g.add_node("cross_file_check", cross_file_check)
    g.add_node("summarize", summarize)
    g.add_edge(START, "review_files")
    g.add_conditional_edges("review_files", needs_cross_file, ["cross_file_check", "summarize"])
    g.add_edge("cross_file_check", "summarize")
    g.add_edge("summarize", END)
    return g.compile()