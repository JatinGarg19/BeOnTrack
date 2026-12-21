"""Builds one grading packet per model case for rubric scoring: the task instructions and records the model saw,
the output BeOnTrack kept after validation, the case's own criteria, and the rubric. Automated check results are left out,
so the rubric grader forms its own view."""
import json
import os
import sys

MODEL_FLOWS = ("self_appraisal", "coach", "guide_plan", "guide_answer", "guide_quiz", "reminder_draft", "reminder_rank", "reminder_summary", "work_summary")

HERE = os.path.dirname(os.path.abspath(__file__))


def main(run_dir, replay_dir):
    cases = {c["id"]: c for c in json.load(open(os.path.join(HERE, "golden_cases.json"), encoding="utf-8"))["cases"]}
    rubric = json.load(open(os.path.join(HERE, "rubric.json"), encoding="utf-8"))
    out_dir = os.path.join(replay_dir, "grading")
    os.makedirs(out_dir, exist_ok=True)
    n = 0
    for line in open(os.path.join(run_dir, "results.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        if r["tags"][0] not in MODEL_FLOWS:
            continue
        c = cases[r["prompt_id"]]
        prompt = json.load(open(os.path.join(replay_dir, "prompts", f"{c['id']}.json"), encoding="utf-8"))
        packet = {"id": c["id"], "flow": c["flow"], "scenario": c["scenario"],
                  "case_criteria": [c["assertion"], *(c.get("judge") or [])],
                  "task_instructions": prompt["system"], "records_and_request": prompt["user"],
                  "output_shown_to_user": r["meta"]["output"], "rubric": rubric}
        with open(os.path.join(out_dir, f"{c['id']}.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(packet, f, indent=1, ensure_ascii=False)
        n += 1
    print(f"wrote {n} grading packets to {out_dir}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
