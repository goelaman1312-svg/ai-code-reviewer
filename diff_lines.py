"""Work out the line numbers inside a diff.

GitHub gives us only the changed pieces of a file (a "patch"). Each piece (a "hunk")
starts with a header like
    @@ -10,6 +12,8 @@
which means: this piece starts at line 10 of the OLD file and at line 12 of the NEW file.
Counting from there gives the NEW-file number of every line. We need those numbers to put
a review comment on the exact line, and GitHub only accepts a comment on a line that is
inside the diff.
"""
import re

# The number after "+" is where the hunk starts in the new file.
HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _walk(patch: str):
    """Go through the patch and give back (new_line_number, text) for every line.
    The number is None for lines that are not in the new file (headers, removed lines)."""
    lines = patch.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # the patch ended with a newline, this is not a real line

    number = None  # stays None until the first hunk header
    for line in lines:
        header = HUNK_HEADER.match(line)
        if header:
            number = int(header.group(1))
            yield None, line
        elif number is None or line.startswith("-") or line.startswith("\\"):
            # "-" was removed; "\" is git's note "No newline at end of file"
            yield None, line
        else:  # "+" added, or " " unchanged
            yield number, line
            number += 1


def commentable_lines(patch: str) -> set:
    """The new-file line numbers where GitHub will accept a comment.
    These are the added lines AND the unchanged lines shown around them."""
    return {number for number, _ in _walk(patch) if number is not None}


def number_patch(patch: str) -> str:
    """The same patch with the new-file line number written in front of each line, so the
    AI can read the number instead of counting. Header lines are left exactly as they are,
    because chunking.py looks for "@@" at the start of a line.

    Do this BEFORE cutting a big patch into pieces."""
    result = []
    for number, line in _walk(patch):
        if HUNK_HEADER.match(line):
            result.append(line)
        elif number is None:
            result.append(f"      | {line}")
        else:
            result.append(f"{number:>5} | {line}")
    return "\n".join(result)
