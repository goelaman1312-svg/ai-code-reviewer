"""Check that the golden dataset is internally consistent.

Run from the project root:  python eval/validate_dataset.py
For every bug it prints the file and line its anchor resolves to.

Two kinds of case exist in labels.json:
  - one-file case:   {"file": "case_01_x.py", ...}
  - multi-file case: {"dir": "case_26_x", "files": ["a.py", "b.py"], ...}
    (every bug there must name its "file")
"""
import json
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).parent / "golden"
CASES_DIR = ROOT / "cases"

data = json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))
errors = []
bug_count = 0
buggy = clean = 0
seen = set()


def case_files(case):
    """Return [(name, path)] for every file in the case."""
    if "dir" in case:
        return [(f, CASES_DIR / case["dir"] / f) for f in case["files"]]
    return [(case["file"], CASES_DIR / case["file"])]


for case in data["cases"]:
    cid = case["id"]
    multi = "dir" in case
    seen.add(case["dir"] if multi else case["file"])
    sources = {}

    for name, path in case_files(case):
        if not path.exists():
            errors.append(f"{cid}: file missing: {path.relative_to(CASES_DIR)}")
            continue
        text = path.read_text(encoding="utf-8")
        sources[name] = text.splitlines()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # case_09 intentionally triggers a SyntaxWarning
            try:
                compile(text, name, "exec")
            except SyntaxError as e:
                errors.append(f"{cid}/{name}: does not compile: {e}")

    if multi:
        on_disk = {p.name for p in (CASES_DIR / case["dir"]).glob("*.py")}
        for extra in sorted(on_disk - set(case["files"])):
            errors.append(f"{cid}: {extra} is in the folder but not listed in 'files'")

    if case["label"] == "clean":
        clean += 1
        if case["bugs"]:
            errors.append(f"{cid}: clean case must have no bugs")
    elif case["label"] == "buggy":
        buggy += 1
        if not case["bugs"]:
            errors.append(f"{cid}: buggy case has no bugs listed")
    else:
        errors.append(f"{cid}: unknown label {case['label']!r}")

    for bug in case["bugs"]:
        bug_count += 1
        if bug["category"] not in data["categories"]:
            errors.append(f"{bug['id']}: bad category {bug['category']!r}")
        if bug["severity"] not in data["severities"]:
            errors.append(f"{bug['id']}: bad severity {bug['severity']!r}")

        # which file does the bug live in?
        if multi:
            fname = bug.get("file")
            if fname not in sources:
                errors.append(f"{bug['id']}: 'file' {fname!r} is missing or not in this case")
                continue
        else:
            fname = case["file"]
            if fname not in sources:
                continue  # already reported as missing

        hits = [i + 1 for i, line in enumerate(sources[fname]) if bug["anchor"] in line]
        if len(hits) != 1:
            errors.append(f"{bug['id']}: anchor {bug['anchor']!r} matches {len(hits)} lines in {fname}")
        else:
            tag = " cross-file" if bug.get("cross_file") else ""
            where = f"{fname}:{hits[0]}"
            print(f"{bug['id']:<14} {where:<26} [{bug['severity']:<6}] {bug['title']}{tag}")

    # clean_files (optional hint) must really have no bug pointing at them
    for cf in case.get("clean_files", []):
        if cf not in case.get("files", []):
            errors.append(f"{cid}: clean_files lists {cf!r} which is not in 'files'")
        if any(b.get("file") == cf for b in case["bugs"]):
            errors.append(f"{cid}: {cf!r} is listed as clean but has a bug")

for entry in sorted(CASES_DIR.iterdir()):
    if entry.name == "__pycache__":
        continue
    if entry.name not in seen:
        errors.append(f"{entry.name}: has no entry in labels.json")

print(f"\n{buggy} buggy cases, {clean} clean cases, {bug_count} labeled bugs")
if errors:
    print("\nPROBLEMS:")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("Dataset OK")
