"""Writes evals/CASES.md from golden_cases.json, so people can review every case without reading JSON."""
import json
import os

# Flows that run on the model (keep in step with make_report.MODEL_FLOWS).
MODEL_FLOWS = ("self_appraisal", "coach", "guide_plan", "guide_answer", "guide_quiz", "reminder_draft", "reminder_rank", "reminder_summary", "work_summary")

HERE = os.path.dirname(os.path.abspath(__file__))
sys_path = os.path.join(HERE, "..", "backend")


def main():
    import sys
    sys.path.insert(0, sys_path)
    sys.path.insert(0, HERE)
    os.environ.setdefault("SESSION_SECRET", "docs-only-" + "x" * 40)
    import judge
    cases = json.load(open(os.path.join(HERE, "golden_cases.json"), encoding="utf-8"))["cases"]
    L = ["# Golden cases", "", "Generated from `golden_cases.json` by `make_cases_md.py`. All data is synthetic.", "",
         f"{len(cases)} cases: {sum(bool(c.get('automated')) for c in cases)} automated, "
         f"{sum(c.get('flow') in MODEL_FLOWS for c in cases)} run on the model.", "",
         "| Id | Flow | Tags | Scenario | Expected |", "|---|---|---|---|---|"]
    for c in cases:
        L.append(f"| {c['id']} | {c.get('flow') or 'not automated'} | {', '.join(c.get('tags', []))} | {c['scenario']} | {c['assertion']} |")
    L += ["", "## Judge rubric (live runs)", "", "Every model case is graded on its flow's base criteria plus any case-specific ones below.", ""]
    for flow, crit in judge.BASE_RUBRIC.items():
        L += [f"**{flow}**", ""] + [f"{i + 1}. {t}" for i, t in enumerate(crit)] + [""]
    L += ["## Case details", ""]
    for c in cases:
        if not c.get("flow"):
            continue
        L += [f"### {c['id']}: {c['scenario']}", "", f"Expected: {c['assertion']}", ""]
        if c.get("test"):
            L += [f"Runs pytest `{c['test']}`.", ""]
        if c.get("input"):
            L += ["Input:", "", "````json", json.dumps(c["input"], indent=1, ensure_ascii=False), "````", ""]
        if c.get("checks"):
            L += ["Checks: " + "; ".join(s["check"] + (" " + json.dumps({k: v for k, v in s.items() if k != "check"}, ensure_ascii=False)
                                                       if len(s) > 1 else "") for s in c["checks"]), ""]
        if c.get("judge"):
            L += ["Extra judge criteria: " + " ".join(c["judge"]), ""]
    with open(os.path.join(HERE, "CASES.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))
    print("wrote evals/CASES.md")


if __name__ == "__main__":
    main()
