# Prompt history

Every prompt version used by the reviewer, with the evaluation result that decided the next change.
All numbers use the golden dataset in `eval/golden/` and the model `gemini-3.1-flash-lite`.

Metrics: **recall** = labeled bugs found. **precision** = findings that were labeled bugs / all findings.
**clean flagged** = clean cases where the reviewer reported something.

## Summary

- v0: one prompt for the whole diff (the first version of the project)
- v1: LangGraph, one prompt per file, then a summary prompt
- v1.1: v1 plus a cross-file step, because v1 missed a bug that spans two files
- v2: strict "definite bugs only" rules, because v1.1 was right but noisy (precision about 25%)
- v2.1: two wording fixes to v2, because v2 stopped reporting hardcoded login passwords (see below)

| Version | Cases | Recall | Precision | Clean flagged |
|---|---|---|---|---|
| v1 | 25 single-file | 20/20 | 22/24 (92%) | 0/6 |
| v1 | 7 multi-file (26-32) | 11/12 | 11/19 (58%) | 1/2 |
| v1.1 | 7 multi-file (26-32) | 12/12 | 12/18 (67%) | 0/2 |
| v1.1 | 8 held-out cross-file (33-40) | 6/6 | 6/24 (25%) | 2/2 |
| v0 as a "single" baseline | 7 multi-file (26-32) | 12/12 | 12/30 (40%) | 2/2 |
| v0 as a "single" baseline | 8 held-out (33-40) | 6/6 | 6/24 (25%) | 2/2 |
| v2 | 25 single-file | 20/20 | 20/20 (100%) | 0/6 |
| v2 | 7 multi-file (26-32) | 11/12 | 11/11 (100%) | 0/2 |
| v2 | 8 cross-file (33-40, no longer held-out) | 6/6 | 6/6 (100%) | 0/2 |
| v2 | all 40 cases | 37/38 (97%) | 37/37 (100%) | 0/10 |
| v2.1 | case_26 (the regression) | 3/3 | 3/3 (100%) | - |
| v2.1 | fresh held-out cases 41-51 | 8/9 | 8/8 (100%) | 0/3 |

What v2 changed: precision went from 25-67% to 100% on the multi-file cases and the clean cases stopped
being flagged. The price was one missed bug: `case_26` lost the hardcoded admin password (`password == "admin123"`),
which v1 and v1.1 had found. The cause is not yet known (the per-file step may have skipped it, or the stricter
summary step may have dropped it). The saved run only keeps the final review, so this needs a separate check.

Notes for honest reading: each row is one run, and Gemini answers vary between runs. The sample is small.
Cases 33-40 were used to spot the noise that v2 targets, so v2 results on them are no longer held-out.

## Why each change was made

- v0 to v1: split the diff per file so each file gets full attention. Result on 25 single-file cases was strong.
- v1 to v1.1: on multi-file PRs v1 missed `case_30` (a function returns a tuple, the caller uses it as one number)
  because it reads one file at a time. Added a step that reads all files together. Recall on cross-file bugs
  went from 1/2 to 2/2, and 6/6 on the unseen cases 33-38.
- v1.1 to v2: about 75% of findings were generic advice ("add validation", "no jitter in retries", "floating point
  for money") or invented problems (an XSS claim in code with no HTML). Added rules that allow only definite
  bugs and forbid that advice.

---

## v0 - single prompt (fallback in app.py, and the `--pipeline single` baseline in eval/run_eval.py)

```
You are a senior software engineer doing a code review.
Review the following code diff. Point out bugs, potential issues, and suggestions for improvement.
Keep it concise and use bullet points.

DIFF:
{diff_text}
```

## v1 - per-file prompt (review_graph.py, node review_files)

```
You are a senior software engineer. Review only this file's diff.
List real bugs and security issues as short bullets. If there are none, say "No issues found."

File: {filename}
{patch}
```

## v1 - summary prompt (node summarize)

```
Below are per-file code review findings.
Write the final review: start with a one-line overall verdict, then group the issues
under High, Medium and Low severity. Keep it concise.

{findings}
```

## v1.1 - cross-file prompt (node cross_file_check, only for PRs with more than one file)

```
You are a senior software engineer. Below are ALL the files changed in one pull request.
Look ONLY for bugs that appear because of how these files interact, for example:
- a function called with the wrong number, order or type of arguments
- a return value used as if it had a different type or shape than the function returns
- a name imported or called that is not defined in the other file
Do NOT repeat problems inside a single file. Ignore style, missing error handling,
missing validation and thread safety. Only report a problem you can point to in the code.
If there are none, reply exactly: No cross-file issues found.

{all files and patches}
```

## v2 - shared rules (BUG_RULES in review_graph.py, used by the per-file, cross-file and fallback prompts)

```
Report ONLY definite bugs. A definite bug is one of these:
- code that crashes or raises an error on input it is meant to handle
- code that returns a wrong result
- a real security vulnerability (injection, hardcoded secret, unsafe deserialization,
  path traversal, weak hashing of passwords, predictable tokens, secrets in logs, and similar)
- a resource leak, or a race condition in code that is stated to run concurrently

For every bug, name the line and state the exact input or situation in which it goes wrong.

Do NOT report any of these: missing input validation, missing error handling or logging,
missing tests, style or naming, performance, floating-point precision for money, retry or
backoff tuning, "could be more robust", misuse by some caller you cannot see, or anything
that depends on code that is not shown. Do not invent vulnerabilities that do not apply
(for example XSS when no HTML is produced). If you are not sure it is a real bug, leave it out.
```

## v2 - what else changed

- Per-file prompt: the rules above, then "List each bug as one short bullet. If there are none, reply exactly: No issues found."
- Cross-file prompt: same three examples plus two more (a unit, letter case or numbering base that differs between
  files; a possibly-None result used without a check), the rules above, and "name the exact line and what goes wrong".
- Summary prompt: use ONLY the issues listed, add no advice of its own, ignore "No issues found" entries, leave out
  empty severity headings, merge duplicates, and reply "No issues found." if nothing real is listed.
- app.py fallback: now uses the same rules instead of asking for "suggestions for improvement".

## v2.1 - fix for the lost hardcoded password

Problem: in `case_26` v2 stopped reporting `password == "admin123"`. Tracing the pipeline showed the per-file step
for `auth.py` reported a theoretical timing attack on `==` instead. Asking that one file 5 times: v1 reported the
hardcoded password 5/5 times, v2 reported it 0/5 times. The summary step dropped nothing.

Likely cause: the rules said "hardcoded secret" (read as API keys) and "weak hashing of passwords" (steered the
model to look for password-related flaws), so it found a theoretical flaw and stopped.

Two wording changes in BUG_RULES:
- "hardcoded secret" became "hardcoded secrets or credentials such as passwords, API keys and tokens written in the source"
- added "theoretical timing attacks on ordinary string comparison" to the do-not-report list

An extra phrase ("disabled certificate checks") was deliberately NOT added, because a fresh test case
(case_46, `verify=False`) tests exactly that, and it must stay unseen by the prompt.

### v2.1 result

`case_26` found the hardcoded admin password again (3/3). On the 11 fresh cases, never used to tune a prompt, the
reviewer found 8 of 9 bugs with no false alarms (all 3 suspicious-looking clean cases stayed clean).

The one miss is `case_44`: `return day_of_week > 5` for "Saturday and Sunday, Monday = 0". The review said
"No issues found." This is a plain off-by-one that v1 style prompts would probably catch. It is a likely cost of the
strict "definite bugs only" rules: the reviewer now stays silent when it is not sure. One run only, so it could also
be chance; a repeat run would tell.
