"""Split big diffs into smaller pieces before sending them to the AI.

A diff ("patch") is made of hunks. Each hunk starts with a line like
    @@ -10,6 +10,8 @@
and lists the changed lines around one place in the file. We cut ONLY between hunks when
we can, so a piece never starts in the middle of a change.

A small diff is returned unchanged (one piece), so normal reviews behave exactly as before.
"""

MAX_CHUNK_CHARS = 12000      # biggest piece we send to the AI in one call
MAX_CHUNKS_PER_FILE = 5      # more pieces than this = too many AI calls for the free tier
OVERVIEW_CHARS_PER_FILE = 6000  # per file, when the AI must see all files at once

CUT_NOTE = "\n[... rest of this file's diff left out because it is too long ...]"


def _split_hunks(patch: str) -> list:
    hunks, current = [], []
    for line in patch.split("\n"):
        if line.startswith("@@") and current:
            hunks.append("\n".join(current))
            current = []
        current.append(line)
    if current:
        hunks.append("\n".join(current))
    return hunks


def _fit_hunk(hunk: str, max_chars: int) -> list:
    """A single hunk bigger than max_chars is cut by lines. Every piece repeats the
    '@@ ... @@' header line, so the AI still knows where in the file it is."""
    if len(hunk) <= max_chars:
        return [hunk]
    lines = hunk.split("\n")
    header = lines[0] if lines[0].startswith("@@") else ""
    body = lines[1:] if header else lines
    budget = max(max_chars - len(header) - 1, 1)

    pieces, current, size = [], [], 0
    for line in body:
        while len(line) > budget:  # one absurdly long line: cut it by characters
            if current:
                pieces.append(current)
                current, size = [], 0
            pieces.append([line[:budget]])
            line = line[budget:]
        if current and size + len(line) + 1 > budget:
            pieces.append(current)
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        pieces.append(current)
    return ["\n".join(([header] if header else []) + p) for p in pieces]


def split_patch(patch: str, max_chars: int = MAX_CHUNK_CHARS) -> list:
    """Return the diff as a list of pieces, each at most about max_chars long."""
    if len(patch) <= max_chars:
        return [patch]
    chunks, current = [], ""
    for hunk in _split_hunks(patch):
        for piece in _fit_hunk(hunk, max_chars):
            if current and len(current) + len(piece) + 1 > max_chars:
                chunks.append(current)
                current = piece
            else:
                current = current + "\n" + piece if current else piece
    if current:
        chunks.append(current)
    return chunks


def shorten_patch(patch: str, max_chars: int = OVERVIEW_CHARS_PER_FILE) -> str:
    """For prompts that show ALL files together: keep only the start of a huge diff."""
    if len(patch) <= max_chars:
        return patch
    return patch[:max_chars] + CUT_NOTE
