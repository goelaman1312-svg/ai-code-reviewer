# Golden dataset

Ground truth for measuring the AI code reviewer.

- `cases/` - 51 cases: 33 single-file and 18 multi-file PRs (case_26 to case_40 and case_49 to case_51, in folders, 2 to 8 files each)
- `labels.json` - every intended bug: location (text anchor), category, severity, explanation
- `../validate_dataset.py` - checks the labels match the code (`python eval/validate_dataset.py`)

## Rules used to build it

1. Each buggy file contains **only** the bugs listed in `labels.json`. Docstrings state the context
   (for example "comes from the URL") so each bug is objectively a bug, not a matter of opinion.
2. Clean files are deliberately tricky: several are fixed versions of a buggy case, and some contain
   code that looks suspicious (`len(items) - 1`, `subprocess`, `hmac`) but is correct.
3. Style nits (naming, missing type hints, missing tests) are **not** bugs and are not counted.

## How to score a run

For each buggy case, a labeled bug counts as **found** if the review describes that problem
(same code location or same root cause). Then:

- **Recall** = bugs found / 47 labeled bugs
- **Precision** = real findings / all findings the reviewer made
  (a finding on a clean case is a false positive unless it is a genuine issue)
- **False-positive rate** = clean cases that received a bug report / 13

Breakdowns by category and severity show where the reviewer is weak.

## Multi-file cases (case_26 to case_32)

Each folder is one small PR. Some files are buggy and some are clean, so the reviewer must find the
bad file without flagging the good ones. `case_28` has 8 files, the most the app reviews per PR.

Two bugs are marked `cross_file: true` (case_29, case_30). They can only be seen by reading two files
together, for example a function called with its arguments swapped. A reviewer that looks at one file
at a time (the LangGraph pipeline) is expected to struggle with these; one prompt holding every file
should do better. The run report shows recall separately for single-file, multi-file and cross-file bugs.

## Held-out cross-file cases (case_33 to case_40)

Six more cross-file bugs, each a different kind: a renamed function, a `None` that is not handled,
a unit mismatch (milliseconds vs seconds), a missing argument, a constant in the wrong letter case,
and a 1-based page number passed to a 0-based function. Two clean cases (case_39, case_40) use the
same patterns written correctly, to check the reviewer stays quiet.

These are marked `held_out: true`. They were written AFTER the cross-file step was added to the
pipeline, and the pipeline must not be tuned on them. If a prompt is changed to fix a miss here,
write new held-out cases before quoting any number.

## Fresh held-out cases (case_41 to case_51)

Written after the v2.1 prompt fix and never used to tune any prompt. They use bug types the prompt rules do not
mention (infinite retry loop, operator precedence, off-by-one on a weekday, shallow copy, a missing attribute),
plus hardcoded credentials in new forms (database password, SMTP password) and a disabled TLS certificate check.
Three clean cases (case_47, case_48, case_51) look suspicious but are correct, to check that the reviewer
does not over-report.
