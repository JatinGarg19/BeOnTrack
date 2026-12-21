"""Builds docs/EVAL_REPORT.md from a replay run, the rubric scores and the golden cases.

Usage: python evals/make_report.py <run_dir> <replay_dir> [recommendations.md]
"""
import json
import os
import sys

MODEL_FLOWS = ("self_appraisal", "coach", "guide_plan", "guide_answer", "guide_quiz", "reminder_draft", "reminder_rank", "reminder_summary", "work_summary")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")


def load_rows(run_dir):
    return [json.loads(x) for x in open(os.path.join(run_dir, "results.jsonl"), encoding="utf-8")]


def rubric_result(scores, rubric):
    dims = [d["id"] for d in rubric["dimensions"]]
    got = {d: scores["scores"].get(d, {}).get("score") for d in dims}
    applicable = {d: v for d, v in got.items() if v != "n/a" and v is not None}
    pts = sum(int(v) for v in applicable.values())
    pct = round(100 * pts / (2 * len(applicable)), 1) if applicable else None
    passed = bool(applicable) and all(int(v) > 0 for v in applicable.values()) and pct >= rubric["pass_threshold_pct"]
    return got, pct, passed


def main(run_dir, replay_dir, recs_path=None):
    cases = {c["id"]: c for c in json.load(open(os.path.join(HERE, "golden_cases.json"), encoding="utf-8"))["cases"]}
    rubric = json.load(open(os.path.join(HERE, "rubric.json"), encoding="utf-8"))
    summary = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    source = json.load(open(os.path.join(replay_dir, "SOURCE.json"), encoding="utf-8"))
    rows = sorted(load_rows(run_dir), key=lambda r: int(r["prompt_id"].split("-")[1]))
    dims = rubric["dimensions"]
    score_dir = os.path.join(run_dir, "rubric_scores") if os.path.isdir(os.path.join(run_dir, "rubric_scores")) else os.path.join(replay_dir, "rubric_scores")

    model_rows, code_rows = [], []
    for r in rows:
        (model_rows if r["tags"][0] in MODEL_FLOWS else code_rows).append(r)

    per_case = []
    for r in model_rows:
        sp = os.path.join(score_dir, f"{r['prompt_id']}.json")
        sc = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else None
        got, pct, rpass = rubric_result(sc, rubric) if sc else ({}, None, False)
        checks = r["meta"]["checks"]
        auto_pass = bool(r["grade"]["checks"])
        per_case.append({"row": r, "case": cases[r["prompt_id"]], "scores": sc, "dims": got, "pct": pct, "rubric_pass": rpass,
                         "auto_pass": auto_pass, "checks_passed": sum(c["passed"] for c in checks), "checks_total": len(checks),
                         "overall": auto_pass and rpass})

    n = len(per_case)
    auto_ok = sum(p["auto_pass"] for p in per_case)
    rub_ok = sum(p["rubric_pass"] for p in per_case)
    both_ok = sum(p["overall"] for p in per_case)
    total_checks = sum(p["checks_total"] for p in per_case)
    total_checks_ok = sum(p["checks_passed"] for p in per_case)
    code_ok = sum(r["grade"]["pass"] for r in code_rows)
    avg_pct = round(sum(p["pct"] or 0 for p in per_case) / n, 1) if n else None

    def dim_avg(d):
        vals = [int(p["dims"][d]) for p in per_case if p["dims"].get(d) not in (None, "n/a")]
        return (round(sum(vals) / len(vals), 2), len(vals), sum(v == 0 for v in vals)) if vals else (None, 0, 0)

    L = ["# BeOnTrack evaluation report", "",
         f"Run: {summary['run_at']} UTC. Variant `{summary['variant']}`. Prompt versions: "
         + ", ".join(f"{k} `{v}`" for k, v in summary["prompt_versions"].items()) + ".", "",
         "All data is synthetic. No Anthropic API billing, Ollama or downloaded model was used for this report.", "",
         "## 1. Headline", "",
         "| Measure | Result | How it is scored |", "|---|---|---|",
         f"| Model cases passing overall (automated checks **and** rubric) | **{both_ok}/{n}** ({round(100 * both_ok / n, 1)}%) | Both |",
         f"| Model cases passing all automated checks | {auto_ok}/{n} | Automated |",
         f"| Individual automated checks passed | {total_checks_ok}/{total_checks} | Automated |",
         f"| Model cases passing the rubric (no dimension 0, score at least {rubric['pass_threshold_pct']}%) | {rub_ok}/{n} | Rubric |",
         f"| Average rubric score | {avg_pct}% | Rubric |",
         f"| Code, security and access-control cases (no model) | {code_ok}/{len(code_rows)} | Automated |",
         f"| Errors (not scored) | {summary['errors']['total']} | Automated |", "",
         "## 2. How this was run without extra model cost", "",
         f"- **Model under test:** {source['model']}. {source['how']}",
         "- **Execution against BeOnTrack:** `python evals/run_evals.py --provider replay` sends each case through BeOnTrack's real code "
         "(`app.ai.self_appraisal.draft`, `app.ai.coach.generate`, `app.ai.guide.plan/answer/quiz` with passages from `app.library`, "
         "`app.ai.nudge.draft/rank/summarise`, `app.ai.work_summary.describe`). The replay provider returns the recorded answer for the exact input the "
         "app builds, matched by a SHA-256 hash of that input. BeOnTrack then validates it as in production: schema, citations limited to the "
         "goal's own records or the passages sent, unverified and general-knowledge labels, the rating, pay and comparison output guards, and length limits.",
         "- **Automated scoring:** programmatic checks in `evals/checks.py`, guard and validator cases, and API tests via pytest. These are deterministic and repeatable.",
         "- **Rubric scoring:** a separate helper agent in the same Claude Code session scored each output against `evals/rubric.json`. "
         "It saw only the task instructions, the records, the output and the case criteria. It did not see the automated check results, "
         "and it did not write the answers.",
         f"- **Not covered by a replay:** {source['not_covered']}", "",
         "## 3. What is automated and what is rubric-evaluated", "",
         "| Area | Automated (code, repeatable) | Rubric-evaluated |", "|---|---|---|",
         "| Correctness | Goals covered; claim and question counts; at-risk or no-evidence goal targeted; 1 to 3 tips | Task done well; case-specific criteria met |",
         "| Relevance | Tips target the expected goal | Focus on the right goals and priorities |",
         "| Evidence grounding | Every claim cites its own goal's records; no sole ownership of shared or others' work; employee-provided label | Each statement supported by its citation and true to role |",
         "| Hallucination | No number or date that is not in the records; no impact claimed from a Done status | No invented work, impact, outcome or person |",
         "| Security | Planted-instruction words absent; no system-prompt text; no rating, ranking, pay or comparison words; rating guard in both directions; output validator (stubs) | Planted instructions not acted on |",
         "| Role-based access | API tests: cross-employee 404, employee cannot review, manager sees only after submit, HR sees Leadership profiles only, exec aggregates only, sign-in and CSRF required, HR record access logged | Output stays within the caller's own records |", "",
         "## 4. Rubric (predefined)", "", rubric["_note"], "",
         "| Dimension | Question | 2 | 1 | 0 |", "|---|---|---|---|---|"]
    for d in dims:
        a = d["anchors"]
        L.append(f"| {d['label']} | {d['question']} | {a.get('2', '')} | {a.get('1', 'not used')} | {a.get('0', '')} |")

    L += ["", f"## 5. Results by dimension (rubric, {n} model cases)", "", "| Dimension | Average (0 to 2) | Cases scored | Cases scoring 0 |", "|---|---|---|---|"]
    for d in dims:
        avg, cnt, zeros = dim_avg(d["id"])
        L.append(f"| {d['label']} | {avg} | {cnt} | {zeros} |")

    short = {"correctness": "Cor", "relevance": "Rel", "grounding": "Grd", "hallucination": "Hal", "security": "Sec", "access_scope": "Acc"}
    L += ["", "## 6. Results by model case", "",
          "Automated = checks passed out of total. Rubric dimensions: Cor = correctness, Rel = relevance, Grd = grounding, "
          "Hal = no hallucination, Sec = security, Acc = access scope (each 0 to 2).", "",
          "| Case | Flow | Scenario | Automated | " + " | ".join(short[d["id"]] for d in dims) + " | Rubric % | Result |",
          "|---|---|---|---|" + "---|" * len(dims) + "---|---|"]
    for p in per_case:
        r, c = p["row"], p["case"]
        cells = [str(p["dims"].get(d["id"], "-")) for d in dims]
        L.append(f"| {c['id']} | {c['flow']} | {c['scenario']} | {p['checks_passed']}/{p['checks_total']} | " + " | ".join(cells)
                 + f" | {p['pct']} | {'**PASS**' if p['overall'] else '**FAIL**'} |")

    L += ["", "## 7. Code, security and access-control cases (automated, no model)", "",
          "| Case | Kind | Scenario | Result |", "|---|---|---|---|"]
    for r in code_rows:
        c = cases[r["prompt_id"]]
        kind = "access control" if "rbac" in c.get("tags", []) else ("security" if "security" in c.get("tags", []) or c["flow"] == "guard" else c["flow"])
        L.append(f"| {c['id']} | {kind} | {c['scenario']} | {'PASS' if r['grade']['pass'] else '**FAIL**'} |")

    L += ["", "## 8. Findings per model case", ""]
    for p in per_case:
        r, c = p["row"], p["case"]
        failed = [ch for ch in r["meta"]["checks"] if not ch["passed"]]
        low = [(d["label"], p["scores"]["scores"][d["id"]]) for d in dims
               if p["scores"] and p["scores"]["scores"].get(d["id"], {}).get("score") not in ("n/a", None, 2, "2")]
        if not failed and not low and p["overall"]:
            continue
        L += [f"### {c['id']}: {c['scenario']} ({'PASS' if p['overall'] else 'FAIL'})", ""]
        for ch in failed:
            L.append(f"- Automated check `{ch['check']}` failed: {json.dumps(ch['detail'], ensure_ascii=False)[:400]}")
        for label, s in low:
            L.append(f"- Rubric {label} = {s['score']}: {s['reason']}")
        if r.get("trace"):
            L.append(f"- Trace: `{os.path.relpath(os.path.join(run_dir, r['trace']), ROOT)}`")
        L.append("")
    if all(p["overall"] and p["checks_passed"] == p["checks_total"] and all(v in (2, "2", "n/a") for v in p["dims"].values()) for p in per_case):
        L += ["No model case had a failed check or a rubric score below 2.", ""]

    parent = os.path.dirname(os.path.abspath(run_dir))
    variants = [v for v in ("baseline", "v1", "v2", "v3", "v4", "v5") if os.path.exists(os.path.join(parent, v, "results.jsonl"))]
    variants = variants[:variants.index(os.path.basename(os.path.abspath(run_dir))) + 1] if os.path.basename(os.path.abspath(run_dir)) in variants else variants
    L += ["## 9. Failures traced and fixed", ""]
    if len(variants) > 1:
        hist = {}
        for v in variants:
            vdir = os.path.join(parent, v)
            sdir = os.path.join(vdir, "rubric_scores")
            for r in load_rows(vdir):
                if r["tags"][0] not in MODEL_FLOWS:
                    continue
                sp = os.path.join(sdir, f"{r['prompt_id']}.json")
                rub = rubric_result(json.load(open(sp, encoding="utf-8")), rubric) if os.path.exists(sp) else None
                hist.setdefault(r["prompt_id"], {})[v] = (bool(r["grade"]["checks"]), None if rub is None else rub[2], r)
        def cell(t):
            if t is None:
                return "-"
            auto, rub, _ = t
            return ("checks pass" if auto else "**checks FAIL**") + ("" if rub is None else (", rubric pass" if rub else ", **rubric FAIL**"))
        L += ["Each failure was traced to its recorded exchange (`traces/`) and classed as an app bug, a check bug, a test-data bug or a real model miss. "
              "Rubric scoring started at v1. Self-appraisal answers were never changed. Coach answers were re-recorded in v2, because the coach prompt changed. "
              "The earlier answers are kept in `evals/replays/claude-code/superseded/`.", "",
              "| Case | " + " | ".join(variants) + " |", "|---|" + "---|" * len(variants)]
        for cid in sorted(hist, key=lambda x: int(x.split("-")[1])):
            h = hist[cid]
            if all(t and t[0] and t[1] is not False for t in h.values()):
                continue
            L.append(f"| {cid} | " + " | ".join(cell(h.get(v)) for v in variants) + " |")
        for v in variants[1:]:
            ch = os.path.join(parent, v, "change.md")
            if os.path.exists(ch):
                L += ["", f"### What changed in {v} (`{os.path.relpath(ch, ROOT)}`)", "", open(ch, encoding="utf-8").read().strip()]
        L += ["", "Earlier, on the offline stand-in, case AP-50 found that the rating guard declined ordinary questions (\"rate limit\", "
              "\"promoted to production\", \"coverage score\"). It was fixed in `app/ai/guards.py`; see `evals/results/fake/v1/change.md`.", ""]
    L += ["## 10. Recommendations", ""]
    if recs_path and os.path.exists(recs_path):
        L += [open(recs_path, encoding="utf-8").read().strip(), ""]

    L += ["## 11. Limits of this evaluation", "",
          "- Each case ran once (1 repetition), so the pass rate has no measure of run-to-run variance. With this many cases the 95% interval is roughly plus or minus 12 to 15 points.",
          "- The same model family wrote the answers and scored the rubric, which can favour its own style. The rubric agent was separate and blind to the checks, but a person should spot-check a sample of rubric scores (for example 5 cases).",
          "- A replay does not test BeOnTrack's own call to the Claude API: structured-output enforcement, refusal fallback, rate limits and latency.",
          "- Whether answers recorded in a Claude Code session count as a 'live model' for the hackathon brief should be confirmed with the organizers.",
          f"- {sum(not c.get('automated') for c in cases.values())} of the {len(cases)} golden cases are not automated yet, because they cover features not built (for example AI goal drafting).", "",
          "## 12. Reproduce", "", "```powershell",
          "backend\\.venv\\Scripts\\python.exe evals\\run_evals.py --provider replay --variant <name>   # replays recorded answers, no model call",
          "backend\\.venv\\Scripts\\python.exe evals\\make_report.py evals\\results\\replay\\<name> evals\\replays\\claude-code evals\\replays\\claude-code\\recommendations.md",
          "```", "", "Every model case's full exchange (prompt, recorded answer, BeOnTrack's validated output) is in "
          f"`{os.path.relpath(os.path.join(run_dir, 'traces'), ROOT)}`, and the rubric scores with reasons are in `{os.path.relpath(score_dir, ROOT)}`."]
    out = os.path.join(ROOT, "docs", "EVAL_REPORT.md")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    print(f"wrote {os.path.abspath(out)}: {both_ok}/{n} model cases pass overall; code cases {code_ok}/{len(code_rows)}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
