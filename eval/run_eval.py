"""Run the AI reviewer on the golden dataset and score it.

Usage (from the project root):
    python eval/run_eval.py                       # all 25 cases, production LangGraph pipeline
    python eval/run_eval.py --pipeline single     # one-prompt baseline, for comparison
    python eval/run_eval.py --cases case_01,case_02
    python eval/run_eval.py --reuse eval/results/<file>.json   # re-judge saved reviews, no review calls
    python eval/run_eval.py --resume eval/results/<file>.json  # continue an interrupted run (finished cases are kept)

The results file is saved after EVERY case, so an interrupted run loses at most one case.

How it works:
  1. Each file of a case (one file, or several for a multi-file PR) is wrapped as a unified-diff "new file" patch, like GitHub sends.
  2. The patch goes through the same review code the webhook uses (review_graph.make_graph).
  3. A second Gemini call (the "judge", temperature 0) compares the review text with the
     labeled bugs and lists which were found and which findings are not labeled bugs.
  4. Metrics are computed in plain Python from the judge's structured answer.

Needs GEMINI_API_KEY in .env. Free-tier rate limits mean a full run takes several minutes.
"""
import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GOLDEN = Path(__file__).resolve().parent / "golden"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
# Same model the webhook uses in app.py. Override with EVAL_MODEL if needed.
DEFAULT_MODEL = "gemini-3.1-flash-lite"


# ---------- pure helpers (no network) ----------

def wrap_as_patch(source: str) -> str:
    """Turn a whole file into the patch text GitHub gives for a newly added file."""
    lines = source.splitlines()
    body = "\n".join("+" + line for line in lines)
    return f"@@ -0,0 +1,{len(lines)} @@\n{body}"


def load_case_files(case):
    """Return [{'filename', 'source'}] for a one-file or multi-file case."""
    base = GOLDEN / "cases"
    if "dir" in case:
        return [{"filename": f, "source": (base / case["dir"] / f).read_text(encoding="utf-8")} for f in case["files"]]
    return [{"filename": case["file"], "source": (base / case["file"]).read_text(encoding="utf-8")}]


def parse_json(text: str):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    return json.loads(text)


def validate_judgment(j, bug_ids):
    """Raise ValueError if the judge's answer is not in the expected shape."""
    if not isinstance(j, dict) or "bugs" not in j or "findings" not in j:
        raise ValueError("judge answer missing 'bugs' or 'findings'")
    returned = {b.get("id"): bool(b.get("found")) for b in j["bugs"]}
    missing = set(bug_ids) - set(returned)
    if missing:
        raise ValueError(f"judge did not rate bugs: {sorted(missing)}")
    for f in j["findings"]:
        m = f.get("matches_bug_id")
        if m is not None and m not in bug_ids:
            raise ValueError(f"judge matched a finding to unknown bug id {m!r}")
    return returned


def score(case_results):
    """Compute metrics from per-case results that have a 'judgment'."""
    total_bugs = found_bugs = 0
    total_findings = matched_findings = 0
    clean_cases = clean_with_findings = 0
    by_cat = defaultdict(lambda: [0, 0])  # category -> [found, total]
    by_sev = defaultdict(lambda: [0, 0])
    by_scope = defaultdict(lambda: [0, 0])  # scope -> [found, total]

    for r in case_results:
        if r.get("error"):
            continue
        found = r["bug_found"]  # {bug_id: bool}
        for b in r["bugs"]:
            total_bugs += 1
            by_cat[b["category"]][1] += 1
            by_sev[b["severity"]][1] += 1
            scopes = ["multi_file" if r.get("n_files", 1) > 1 else "single_file"]
            if b.get("cross_file"):
                scopes.append("cross_file")
            for sc in scopes:
                by_scope[sc][1] += 1
            if found[b["id"]]:
                found_bugs += 1
                by_cat[b["category"]][0] += 1
                by_sev[b["severity"]][0] += 1
                for sc in scopes:
                    by_scope[sc][0] += 1
        total_findings += len(r["findings"])
        matched_findings += sum(1 for f in r["findings"] if f.get("matches_bug_id"))
        if r["label"] == "clean":
            clean_cases += 1
            if r["findings"]:
                clean_with_findings += 1

    def ratio(a, b):
        return None if b == 0 else a / b

    return {
        "recall": ratio(found_bugs, total_bugs),
        "bugs_found": found_bugs,
        "bugs_total": total_bugs,
        "precision": ratio(matched_findings, total_findings),
        "findings_matched": matched_findings,
        "findings_total": total_findings,
        "false_positive_rate": ratio(clean_with_findings, clean_cases),
        "clean_flagged": clean_with_findings,
        "clean_total": clean_cases,
        "by_category": {k: {"found": v[0], "total": v[1]} for k, v in sorted(by_cat.items())},
        "by_severity": {k: {"found": v[0], "total": v[1]} for k, v in sorted(by_sev.items())},
        "by_scope": {k: {"found": v[0], "total": v[1]} for k, v in sorted(by_scope.items())},
    }


def pct(x):
    return "n/a" if x is None else f"{x * 100:.0f}%"


# ---------- Gemini ----------

def make_clients(model_name):
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    load_dotenv(ROOT / ".env")
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set (put it in .env)")
    client = genai.Client(api_key=key)
    reviewer = GeminiModel(client, model_name)
    judge = GeminiModel(
        client,
        model_name,
        types.GenerateContentConfig(temperature=0, response_mime_type="application/json"),
    )
    return reviewer, judge


class GeminiModel:
    """Tiny wrapper so the rest of this file can keep calling model.generate_content(prompt)."""

    def __init__(self, client, model_name, config=None):
        self.client, self.model_name, self.config = client, model_name, config

    def generate_content(self, prompt):
        return self.client.models.generate_content(
            model=self.model_name, contents=prompt, config=self.config
        )


def call_with_retry(model, prompt):
    """Like app.py's ask_gemini, but raises instead of returning an error string,
    so an API failure is never scored as if it were a real review."""
    last = None
    for attempt in range(3):
        try:
            return model.generate_content(prompt).text
        except Exception as e:  # noqa: BLE001
            last = e
            if "API key not valid" in str(e) or "401" in str(e)[:20]:
                raise RuntimeError("Gemini rejected the API key. Check GEMINI_API_KEY in .env.") from e
            print(f"    Gemini error (try {attempt + 1}/3): {e}")
            if attempt < 2:
                time.sleep(40)
    raise RuntimeError(f"Gemini failed 3 times: {last}")


def run_review(reviewer, pipeline, files, pause):
    def ask(prompt):
        out = call_with_retry(reviewer, prompt)
        time.sleep(pause)
        return out

    if pipeline == "graph":
        from findings import GEMINI_CONFIG
        from review_graph import make_graph

        form_model = GeminiModel(reviewer.client, reviewer.model_name, GEMINI_CONFIG)

        def ask_json(prompt):
            return call_with_retry(form_model, prompt)  # the graph does the pausing

        graph = make_graph(ask, ask_json)
        return graph.invoke({"files": files, "findings": [], "summary": ""})["summary"]

    # "single": same prompt as get_ai_review in app.py
    diff_text = "".join(f"File: {x['filename']}\n{x['patch']}\n\n" for x in files)
    return ask(
        f"""You are a senior software engineer doing a code review.
Review the following code diff. Point out bugs, potential issues, and suggestions for improvement.
Keep it concise and use bullet points.

DIFF:
{diff_text}
"""
    )


JUDGE_PROMPT = """You are grading an automated code review against a known answer key.

THE CODE UNDER REVIEW:
{code}

ANSWER KEY - the only real bugs in this code (may be empty). Each says which file it is in:
{bugs_json}

THE REVIEW TO GRADE:
\"\"\"
{review}
\"\"\"

Do two things.

1. For EACH bug in the answer key, decide if the review identified it. It counts as found if the
   review points at the same problem (same code or same root cause), even in different words.
   A vague remark that does not describe this specific problem does not count.

2. List every distinct FINDING in the review: a claim that the code has a bug, security issue or
   correctness problem. Do NOT list pure style or readability suggestions (naming, comments,
   type hints, docstrings, adding tests), praise, or "No issues found". For each finding give
   "matches_bug_id" = the answer-key id it corresponds to, or null if it matches none.

Answer with JSON only, in exactly this shape:
{{"bugs": [{{"id": "<bug id>", "found": true}}],
  "findings": [{{"text": "<short paraphrase>", "matches_bug_id": "<bug id or null>"}}]}}
"""


def run_judge(judge, case, code, review, pause):
    prompt = JUDGE_PROMPT.format(
        code=code,
        bugs_json=json.dumps(
            [
                {"id": b["id"], "file": b.get("file", case.get("file")), "title": b["title"], "description": b["description"]}
                for b in case["bugs"]
            ],
            indent=2,
        ),
        review=review,
    )
    bug_ids = [b["id"] for b in case["bugs"]]
    last = None
    for _ in range(2):  # one extra try if the JSON is malformed
        raw = call_with_retry(judge, prompt)
        time.sleep(pause)
        try:
            j = parse_json(raw)
            found = validate_judgment(j, bug_ids)
            return found, j["findings"]
        except (ValueError, json.JSONDecodeError) as e:
            last = e
    raise RuntimeError(f"judge returned unusable output: {last}")


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pipeline", choices=["graph", "single"], default="graph")
    ap.add_argument("--cases", help="comma-separated case ids, e.g. case_01,case_05")
    ap.add_argument("--pause", type=float, default=13, help="seconds to wait after each Gemini call (free-tier limit)")
    ap.add_argument("--reuse", help="results JSON from an earlier run: reuse its review text, only re-judge")
    ap.add_argument("--model", default=os.getenv("EVAL_MODEL", DEFAULT_MODEL))
    ap.add_argument("--resume", help="results JSON of an interrupted run: keep its finished cases and continue in the same file")
    ap.add_argument("--tag", default="", help="label added to the results file name, e.g. crossfile")
    args = ap.parse_args()

    labels = json.loads((GOLDEN / "labels.json").read_text(encoding="utf-8"))
    cases = labels["cases"]
    if args.cases:
        wanted = {c.strip() for c in args.cases.split(",")}
        unknown = wanted - {c["id"] for c in cases}
        if unknown:
            sys.exit(f"unknown case ids: {sorted(unknown)}")
        cases = [c for c in cases if c["id"] in wanted]

    saved_reviews = {}
    if args.reuse:
        old = json.loads(Path(args.reuse).read_text(encoding="utf-8"))
        saved_reviews = {r["id"]: r["review"] for r in old["cases"] if r.get("review")}

    reviewer, judge = make_clients(args.model)
    results = []
    done = {}
    RESULTS_DIR.mkdir(exist_ok=True)
    if args.resume:
        out = Path(args.resume)
        prev = json.loads(out.read_text(encoding="utf-8"))
        if prev.get("pipeline") != args.pipeline:
            sys.exit(f"--resume file used pipeline {prev.get('pipeline')!r}, but --pipeline is {args.pipeline!r}")
        done = {r["id"]: r for r in prev["cases"] if not r.get("error")}
    else:
        out = RESULTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{args.pipeline}{'_' + args.tag if args.tag else ''}.json"

    def checkpoint():
        out.write_text(
            json.dumps({"pipeline": args.pipeline, "model": args.model, "metrics": score(results), "cases": results}, indent=2),
            encoding="utf-8",
        )

    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['id']} ({case['label']}, {len(case['bugs'])} bug(s))")
        if case["id"] in done:
            print("    already done (kept from the resumed file)")
            results.append(done[case["id"]])
            continue
        loaded = load_case_files(case)
        code = "\n\n".join(f"=== File: {f['filename']} ===\n{f['source']}" for f in loaded)
        files = [{"filename": f["filename"], "patch": wrap_as_patch(f["source"])} for f in loaded]
        rec = {
            "id": case["id"],
            "files": [f["filename"] for f in loaded],
            "n_files": len(loaded),
            "label": case["label"],
            "bugs": case["bugs"],
            "review": None,
            "bug_found": None,
            "findings": None,
            "error": None,
        }
        try:
            if case["id"] in saved_reviews:
                rec["review"] = saved_reviews[case["id"]]
            else:
                rec["review"] = run_review(reviewer, args.pipeline, files, args.pause)
            rec["bug_found"], rec["findings"] = run_judge(judge, case, code, rec["review"], args.pause)
            hit = sum(rec["bug_found"].values())
            print(f"    found {hit}/{len(case['bugs'])}, findings {len(rec['findings'])}")
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)
            print(f"    ERROR (case excluded from scoring): {e}")
        results.append(rec)
        checkpoint()

    metrics = score(results)
    errored = [r["id"] for r in results if r["error"]]

    print("\n" + "=" * 52)
    print(f"Pipeline: {args.pipeline}   Model: {args.model}")
    print(f"Cases scored: {len(results) - len(errored)}/{len(results)}" + (f"   (errors: {errored})" if errored else ""))
    print("-" * 52)
    print(f"Recall              {pct(metrics['recall']):>5}   ({metrics['bugs_found']}/{metrics['bugs_total']} labeled bugs found)")
    print(f"Precision           {pct(metrics['precision']):>5}   ({metrics['findings_matched']}/{metrics['findings_total']} findings were labeled bugs)")
    print(f"False-positive rate {pct(metrics['false_positive_rate']):>5}   ({metrics['clean_flagged']}/{metrics['clean_total']} clean cases flagged)")
    for title, key in (("By scope (recall)", "by_scope"), ("By severity", "by_severity"), ("By category", "by_category")):
        print(f"\n{title}:")
        for name, v in metrics[key].items():
            print(f"  {name:<12} {v['found']}/{v['total']}")
    missed = [(r["id"], b["title"]) for r in results if not r["error"] for b in r["bugs"] if not r["bug_found"][b["id"]]]
    if missed:
        print("\nMissed bugs:")
        for cid, title in missed:
            print(f"  {cid}: {title}")
    extras = [(r["id"], f["text"]) for r in results if not r["error"] for f in r["findings"] if not f.get("matches_bug_id")]
    if extras:
        print("\nUnmatched findings (review by hand: false alarms, or real issues missing from the key?):")
        for cid, text in extras:
            print(f"  {cid}: {text}")

    checkpoint()
    print(f"\nFull results saved to {out.resolve().relative_to(ROOT)}")


if __name__ == "__main__":
    main()
