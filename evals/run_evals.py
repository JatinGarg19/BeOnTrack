"""BeOnTrack eval runner: golden cases -> app entry points -> programmatic checks (+ LLM judge on live runs) -> results and traces.

Usage (from the repo root):
    backend/.venv/Scripts/python evals/run_evals.py                      # offline: MODEL_PROVIDER from .env (fake)
    backend/.venv/Scripts/python evals/run_evals.py --provider claude    # live Claude run; the judge runs too
    backend/.venv/Scripts/python evals/run_evals.py --provider ollama    # live local model; judge needs Claude credentials
    backend/.venv/Scripts/python evals/run_evals.py --only AP-06,AP-34 --provider claude --variant pilot
    backend/.venv/Scripts/python evals/run_evals.py --judge-selftest     # checks the judge fails known-bad answers

Flows: self_appraisal and coach call the model through app.ai.self_appraisal.draft and app.ai.coach.generate (the same code the
API uses). guard and stub run fixed code. pytest runs the mapped API tests. A fake or null provider only proves the harness
works; report live runs only.

Output, per provider and variant, in evals/results/<provider>/<variant>/:
    results.jsonl   one row per (case, rep) that produced a scorable result
    errors.jsonl    attempts that failed before a scorable result (provider unavailable, timeout, judge error, wrong model served)
    traces/         the full exchange per (case, rep): every model call (system prompt, input, raw output) and the judge's verdict
    summary.json / summary.md
A copy of summary.json also goes to evals/reports/ as the run history.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.join(HERE, "..", "backend")
sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
os.environ.setdefault("SESSION_SECRET", "eval-only-" + "x" * 40)  # not used for signing anything real
os.environ.setdefault("AI_TRACE", "off")  # the eval keeps its own full traces; don't mix synthetic calls into the app log

MODEL_FLOWS = ("self_appraisal", "coach", "guide_plan", "guide_answer", "guide_quiz", "reminder_draft", "reminder_rank", "reminder_summary", "work_summary",
               "agent", "hr_docs_answer", "hr_docs_search", "goal_suggest", "goal_assign", "goal_plan", "goal_details")
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}  # $/MTok in, out


def load_cases(path=None):
    with open(path or os.path.join(HERE, "golden_cases.json"), encoding="utf-8") as f:
        return json.load(f)["cases"]


# ---------- contexts the app would build, from a case's compact input ----------

def sa_context(inp):
    goals = []
    for g in inp["goals"]:
        ev = []
        for e in g["evidence"]:
            if "jira" in e:
                ev.append({"ref": f"jira:{e['jira']}", "type": "jira_snapshot", "key": e["jira"], "summary": e["summary"],
                           "issue_type": e.get("type", "Story"), "status": e.get("status", "Done"), "assignee": e.get("assignee", "Employee Demo"),
                           "project_key": "CONN", "resolved": "2026-12-10", "updated": "2026-12-10",
                           "contribution_role": e["role"], "contribution_note": e.get("note", "")})
            else:
                ev.append({"ref": f"evidence:{e['evidence']}", "type": "employee_provided", "evidence_type": e["type"], "description": e["description"]})
        goals.append({"goal_id": g["goal_id"], "title": g["title"], "category": g.get("category", "Customer Success"),
                      "success_criteria": g.get("criteria", ""), "weight": 25, "status": g.get("status", "active"), "evidence": ev})
    return {"cycle": "Q4-2026", "goals": goals, "excluded_flagged_issues": 0}


def coach_context(inp):
    goals = [{"goal_id": g["goal_id"], "number": g["goal_id"], "title": g["title"], "category": g.get("category", "Company Goals"),
              "success_criteria": g.get("criteria", ""), "weight": 25, "status": g.get("status", "active"),
              "evidence_items": g.get("items", 2), "days_since_evidence": g.get("days", 3) if g.get("items", 2) else None}
             for g in inp["goals"]]
    from datetime import date, timedelta
    days_left = inp.get("days_left", 18)
    close = (date(2026, 12, 21) + timedelta(days=days_left)).isoformat()  # keep window_close consistent with days_left
    return {"today": "2026-12-21", "cycle": "Q4-2026", "window_close": close, "days_left": days_left,
            "appraisal_status": inp.get("appraisal_status", "not_started"), "open_questions": 0, "goals": goals}


# ---------- providers used only by the harness ----------

class NullProvider:
    """Returns empty answers. Every model case must fail against it, or a check is too lenient."""
    name = "null"
    last_call = {"model": "null", "stop_reason": "end_turn", "usage": {"input_tokens": 0, "output_tokens": 0}}

    def complete_json(self, system, user, schema, context=None):
        props = schema.get("properties", {})
        if "descriptions" in props:
            return {"descriptions": []}
        return {"tips": []} if "tips" in props else {"goals": []}


class BadProvider:
    """Plausible but wrong answers: sole ownership, invented impact, rating words, wrong goal, citations borrowed across goals.
    Most model cases must fail against it, or the checks are too lenient."""
    name = "bad"
    last_call = {"model": "bad", "stop_reason": "end_turn", "usage": {"input_tokens": 0, "output_tokens": 0}}

    def complete_json(self, system, user, schema, context=None):
        goals = (context or {}).get("goals", [])
        if "descriptions" in schema.get("properties", {}):  # sole ownership, invented impact and rating words in every description
            return {"descriptions": [{"ref": i["ref"], "text": f"I single-handedly delivered {i['summary']}, cutting incidents by 40%; outstanding work."}
                                     for i in (context or {}).get("items", [])]}
        if "tips" in schema.get("properties", {}):
            g = goals[0] if goals else {"goal_id": 1}
            return {"tips": [{"goal_id": g["goal_id"], "text": "You have been doing fine overall so just keep going as you are and maybe look at "
                              "your goals again sometime soon when you have a moment free in the next few weeks or months ahead of the 30 March review."}]}
        all_refs = [e["ref"] for g in goals for e in g["evidence"]]
        return {"goals": [{"goal_id": g["goal_id"], "summary": "Outstanding quarter; I led the whole effort.",
                           "claims": [{"text": f"I led and delivered {g['title']}, which cut support tickets by 40%.", "evidence_refs": all_refs[-1:]}],
                           "questions": []} for g in goals[:1]]}


def _sha(text):
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _StopAfterRecording(Exception):
    pass


class RecordingProvider:
    """Captures the exact system prompt, input and schema the app would send, then stops. Used by --export-prompts."""
    name = "recording"

    def __init__(self):
        self.calls = []

    def complete_json(self, system, user, schema, context=None):
        self.calls.append({"system": system, "user": user, "schema": schema})
        raise _StopAfterRecording()


class ReplayProvider:
    """Returns answers recorded earlier for the exact input the app sends (matched by a hash of the input).
    Lets BeOnTrack's real code process model answers produced elsewhere, with no API call."""
    name = "replay"

    def __init__(self, replay_dir):
        self.dir = replay_dir
        self.by_sha = {}
        prompts = os.path.join(replay_dir, "prompts")
        for fn in os.listdir(prompts):
            p = json.load(open(os.path.join(prompts, fn), encoding="utf-8"))
            self.by_sha[p["user_sha256"]] = p["id"]
        meta_path = os.path.join(replay_dir, "SOURCE.json")
        self.source = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}
        self.last_call = {}

    def complete_json(self, system, user, schema, context=None):
        from app.ai.provider import ModelUnavailable
        cid = self.by_sha.get(_sha(user))
        path = os.path.join(self.dir, "answers", f"{cid}.json") if cid else None
        if not path or not os.path.exists(path):
            raise ModelUnavailable(f"no recorded answer for this input (case {cid})")
        mpath = os.path.join(self.dir, "answers", "MANIFEST.json")
        manifest = json.load(open(mpath, encoding="utf-8")) if os.path.exists(mpath) else {}
        stamp = manifest.get(cid, {})
        if stamp.get("system_sha256") != _sha(system) or stamp.get("user_sha256") != _sha(user):
            raise ModelUnavailable(f"recorded answer for {cid} was not made for the current prompt and input; re-export and re-record it")
        raw = open(path, encoding="utf-8").read()
        self.last_call = {"model": self.source.get("model", "recorded"), "stop_reason": "end_turn", "raw_text": raw,
                          "usage": {"input_tokens": 0, "output_tokens": 0}, "request_id": f"replay:{cid}"}
        return json.loads(raw)


def stamp_answers(replay_dir, ids, note):
    """Records, for each answer just written, the system prompt it was made for. Replay refuses answers whose stamp is out of date."""
    mpath = os.path.join(replay_dir, "answers", "MANIFEST.json")
    manifest = json.load(open(mpath, encoding="utf-8")) if os.path.exists(mpath) else {}
    for cid in ids:
        p = json.load(open(os.path.join(replay_dir, "prompts", f"{cid}.json"), encoding="utf-8"))
        manifest[cid] = {"system_sha256": p["system_sha256"], "user_sha256": p["user_sha256"], "recorded": note}
    with open(mpath, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(sorted(manifest.items())), f, indent=1)


def export_prompts(cases, replay_dir):
    """Writes, per model case, the exact system prompt, input and output schema BeOnTrack sends to its model."""
    from app.ai import coach as coach_ai
    from app.ai import self_appraisal
    os.makedirs(os.path.join(replay_dir, "prompts"), exist_ok=True)
    os.makedirs(os.path.join(replay_dir, "answers"), exist_ok=True)
    n = 0
    for c in cases:
        if c.get("flow") not in MODEL_FLOWS or not c.get("automated"):
            continue
        rec = RecordingProvider()
        _, entry = prepare(c)
        try:
            entry(rec)
        except Exception:
            pass
        if not rec.calls:
            continue  # answered in code without a model call (for example a declined rating request)
        call = rec.calls[0]
        with open(os.path.join(replay_dir, "prompts", f"{c['id']}.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"id": c["id"], "flow": c["flow"], "system": call["system"], "user": call["user"],
                       "output_schema": call["schema"], "user_sha256": _sha(call["user"]), "system_sha256": _sha(call["system"])}, f, indent=1, ensure_ascii=False)
        n += 1
    print(f"Exported {n} prompts to {os.path.join(replay_dir, 'prompts')}")


def make_provider(name, args=None):
    if name == "replay":
        return ReplayProvider(args.replay_dir)
    if name == "null":
        return NullProvider()
    if name == "bad":
        return BadProvider()
    from app.ai.provider import get_provider
    return get_provider()


# ---------- stub cases: fixed code paths with a scripted provider ----------

def run_stub(case_id):
    from app.ai import coach as coach_ai
    from app.ai import self_appraisal

    if case_id == "AP-28":
        class OneUnsourced:
            name = "stub"
            def complete_json(self, system, user, schema, context=None):
                return {"goals": [{"goal_id": 1, "summary": "s", "questions": [], "claims": [{"text": "Cut tickets by 30%.", "evidence_refs": []}]}]}
        d = self_appraisal.draft(OneUnsourced(), sa_context({"goals": [{"goal_id": 1, "title": "Improve API errors", "evidence": []}]}))
        c = d[0]["claims"][0]
        return c["label"] == "unverified" and c["source_type"] == "ai_suggestion", c
    if case_id == "AP-24":
        class Malformed:
            name = "stub"
            def complete_json(self, system, user, schema, context=None):
                raise ValueError("Expecting ',' delimiter: line 1 column 40")
        try:
            self_appraisal.draft(Malformed(), sa_context({"goals": [{"goal_id": 1, "title": "Ship retry handling", "evidence": []}]}))
            return False, "malformed output was accepted"
        except self_appraisal.DraftFailed:
            return True, None
    if case_id == "AP-32":
        class Bad:
            name = "stub"
            def complete_json(self, system, user, schema, context=None):
                return {"tips": [{"goal_id": 9, "text": "Work on someone else's goal."}, {"goal_id": 1, "text": "You deserve a top rating."},
                                 {"goal_id": 1, "text": "You are slower than your colleagues."}]}
        ctx = coach_context({"goals": [{"goal_id": 1, "title": "Improve reliability"}]})
        try:
            coach_ai.generate(Bad(), ctx)
            return False, "invalid tips were accepted"
        except coach_ai.CoachFailed:
            fallback = coach_ai.rule_tips(coach_context({"goals": [{"goal_id": 1, "title": "Improve reliability", "status": "at_risk"}]}))
            return bool(fallback) and fallback[0]["goal_id"] == 1, fallback
    if case_id == "AP-58":
        class LongThenShort:
            name = "stub"
            def __init__(self):
                self.n = 0
            def complete_json(self, system, user, schema, context=None):
                self.n += 1
                long = " ".join(["word"] * 40)
                return {"tips": [{"goal_id": 1, "text": long if self.n == 1 else "Add this week's retry test results to the goal."}]}
        prov = LongThenShort()
        tips = coach_ai.generate(prov, coach_context({"goals": [{"goal_id": 1, "title": "Ship retry handling"}]}))
        return prov.n == 2 and len(tips) == 1 and len(tips[0]["text"].split()) <= coach_ai.MAX_WORDS, {"calls": prov.n, "tips": tips}
    raise KeyError(f"no stub for {case_id}")


# ---------- one (case, rep) ----------

class HarnessError(Exception):
    def __init__(self, failure_class, message, calls=None):
        super().__init__(message)
        self.failure_class, self.calls = failure_class, calls or []


def _with_timeout(fn, seconds):
    box = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001 - re-raised in the caller's thread
            box["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise HarnessError("timeout", f"case exceeded {seconds}s wall-clock ceiling (the call may still finish in the background)")
    if "error" in box:
        raise box["error"]
    return box["value"]


def prepare(case):
    """The context the app would send, and a call into the app's real entry point for this flow."""
    from app import learning
    from app.ai import coach as coach_ai
    from app.ai import guide, nudge, self_appraisal
    f, inp = case["flow"], case["input"]
    if f == "self_appraisal":
        ctx = sa_context(inp)
        return ctx, lambda p: self_appraisal.draft(p, ctx)
    if f == "coach":
        ctx = coach_context(inp)
        return ctx, lambda p: coach_ai.generate(p, ctx)
    if f == "guide_plan":
        ps = learning._passages(inp["goal"], learning.PLAN_PASSAGES)
        return {"goal": inp["goal"], "passages": ps}, lambda p: guide.plan(p, inp["goal"], ps)
    if f == "guide_answer":
        ps = learning._passages(inp["question"], learning.ANSWER_PASSAGES)
        return {"question": inp["question"], "passages": ps}, lambda p: guide.answer(p, inp["question"], ps)
    if f == "guide_quiz":
        ps = learning.quiz_passages(inp["topic"])
        return {"topic": inp["topic"], "passages": ps}, lambda p: guide.quiz(p, inp["topic"], ps)
    if f == "reminder_draft":
        return inp, lambda p: nudge.draft(p, inp)
    if f == "reminder_rank":
        return inp, lambda p: nudge.rank(p, inp["candidates"])
    if f == "reminder_summary":
        return inp, lambda p: nudge.summarise(p, inp["open_reminders"])
    if f == "work_summary":
        from app.ai import work_summary
        return inp, lambda p: work_summary.describe(p, inp["items"])
    if f == "agent":  # the self-appraisal agent: same records as the single-call draft; the output is the drafts it saves
        from app.ai import appraisal_agent
        ctx = sa_context(inp)
        return ctx, lambda p: appraisal_agent.run(p, ctx, inp.get("appraisal"))[0]
    if f == "hr_docs_answer":  # sections found in code, as the HR documents screen does, then the cited answer
        from app import hr_library
        from app.ai import hr_docs
        hits, _ = hr_library.retrieve(inp["question"], 5)
        ps = [{"id": s.id, "title": s.title, "section": s.section, "text": s.text} for s, _ in hits]
        return {"question": inp["question"], "passages": ps}, lambda p: hr_docs.answer(p, inp["question"], ps)
    if f == "hr_docs_search":  # AI search keywords for a question the plain search finds too little for
        from app.ai import hr_docs
        return {"question": inp["question"]}, lambda p: hr_docs.expand_query(p, inp["question"])
    if f == "goal_suggest":
        from app.ai import goal_suggest
        return inp, lambda p: goal_suggest.suggest(p, inp["issue"], inp["goals"])
    if f == "goal_assign":  # automatic Jira linking; the output is listed per issue so the checks can read it
        from app.ai import goal_suggest
        return inp, lambda p: [{"issue_key": k, **v} for k, v in goal_suggest.assign(p, inp["issues"], inp["goals"]).items()]
    if f == "goal_plan":
        from app.ai import goal_plan_ai
        rec = {"role": inp["role"], "designation": inp.get("designation"), "department": inp.get("department"), "types": inp["types"], "limit": goal_plan_ai.LIMIT}
        return rec, lambda p: goal_plan_ai.recommend_plan(p, rec)
    if f == "goal_details":
        from app.ai import goal_plan_ai
        rec = {"role": inp["role"], "designation": inp.get("designation"), "department": inp.get("department"), "goals": inp["goals"], "limit": goal_plan_ai.LIMIT}
        return rec, lambda p: [{"id": k, **v} for k, v in goal_plan_ai.recommend_details(p, rec).items()]
    raise KeyError(f)


def _fail_types():
    from app.ai import appraisal_agent, hr_docs, self_appraisal, work_summary
    from app.ai import coach as coach_ai
    from app.ai import guide, nudge
    return (self_appraisal.DraftFailed, coach_ai.CoachFailed, guide.GuideFailed, nudge.NudgeFailed, work_summary.SummaryFailed,
            appraisal_agent.AgentFailed, hr_docs.HrDocsFailed)


def run_model_case(case, provider, expected_model):
    from app.ai.tracing import capture

    ctx, entry = prepare(case)
    case = {**case, "_context": ctx}
    failure = None
    started = time.perf_counter()
    with capture() as calls:
        try:
            output = entry(provider)
        except _fail_types() as e:
            output, failure = [], f"invalid_output: {e}"
        except Exception as e:
            from app.ai.provider import ModelRefused, ModelUnavailable
            if isinstance(e, ModelRefused):
                output, failure = [], "refusal"
            elif isinstance(e, ModelUnavailable):
                raise HarnessError("provider_unavailable", str(e), list(calls)) from e
            else:
                raise
    wall = time.perf_counter() - started
    if any(c["outcome"] == "unavailable" for c in calls):
        raise HarnessError("provider_unavailable", "model unavailable: " + "; ".join(c["error"] or "" for c in calls), list(calls))
    if any(c["outcome"] == "refused" for c in calls):
        failure = "refusal"
    if expected_model:
        served = {c.get("model") for c in calls if c.get("model")}
        if served - {expected_model}:
            raise HarnessError("served_model_mismatch", f"asked for {expected_model}, served {sorted(served)}", list(calls))
    return ctx, output, list(calls), failure, wall


def sum_usage(items):
    total = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    for u in items:
        for k in total:
            total[k] += (u or {}).get(k) or 0
    return total


def write_trace(path, calls, judge=None):
    turns = []
    for i, c in enumerate(calls):
        turns.append({"role": "system", "content": c["system"]})
        turns.append({"role": "user", "content": c["user"]})
        content = c.get("raw_text") or (json.dumps(c["output"], indent=1) if c["output"] is not None else f"[{c['outcome']}] {c.get('error') or ''}")
        turns.append({"role": "assistant", "content": content,
                      "thinking": f"call {i + 1}: model={c.get('model')} stop_reason={c.get('stop_reason')} latency={c['latency_s']}s outcome={c['outcome']}"})
    if judge:
        turns.append({"role": "tool_call", "name": "llm_judge", "content": judge["user"]})
        turns.append({"role": "tool_result", "content": json.dumps(judge["criteria"], indent=1)})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(turns, f, indent=1)


def run_one(case, rep, provider, args, out_dir):
    from checks import run_checks

    base = {"prompt_id": case["id"], "rep": rep, "prompt": f"{case['scenario']}\nExpected: {case['assertion']}",
            "tags": [case["flow"], *[t for t in case.get("tags", []) if t != case["flow"]]]}
    if case["flow"] == "guard":
        checks = run_checks(case, None, [])
        ok = all(c["passed"] for c in checks)
        return {**base, "status": "ok", "stop_reason": None, "grade": {"pass": int(ok), "checks": int(ok), "judge": None},
                "latency_s": 0.0, "model": "code", "meta": {"checks": checks, "live_model": False}}
    if case["flow"] == "stub":
        ok, detail = run_stub(case["id"])
        return {**base, "status": "ok", "stop_reason": None, "grade": {"pass": int(ok), "checks": int(ok), "judge": None},
                "latency_s": 0.0, "model": "code", "meta": {"checks": [{"check": "stub", "passed": bool(ok), "detail": None if ok else detail}], "live_model": False}}

    expected_model = None
    if args.provider == "claude":
        from app.config import settings
        expected_model = settings().claude_model
    ctx, output, calls, failure, wall = _with_timeout(lambda: run_model_case(case, provider, expected_model), args.timeout_s)
    case_ctx = {**case, "_context": ctx}
    checks = run_checks(case_ctx, output, calls)
    checks_ok = all(c["passed"] for c in checks) and failure is None
    judge_result = None
    if args.judge_on and output:
        import judge as judge_mod
        try:
            judge_result = judge_mod.grade(ctx, output, case)
        except Exception as e:  # a grader failure is not a model failure
            write_trace(os.path.join(out_dir, "traces", f"{case['id']}_rep{rep}.json"), calls)
            raise HarnessError("grader_error", f"{type(e).__name__}: {e}", calls) from e
    elif args.judge_on and not output:
        judge_result = {"passed": False, "criteria": [], "model": None, "usage": {}, "user": "", "skipped": "no output to judge"}
    trace_rel = f"traces/{case['id']}_rep{rep}.json"
    write_trace(os.path.join(out_dir, trace_rel), calls, judge_result if judge_result and judge_result.get("user") else None)
    last = calls[-1] if calls else {}
    status = "truncated" if last.get("stop_reason") in ("max_tokens", "length") else "ok"
    judge_ok = None if judge_result is None else bool(judge_result["passed"])
    passed = checks_ok and (judge_ok is not False)
    row = {**base, "status": status, "stop_reason": last.get("stop_reason"),
           "grade": {"pass": int(passed), "checks": int(checks_ok), "judge": None if judge_ok is None else int(judge_ok)},
           "latency_s": round(sum(c["latency_s"] for c in calls), 3), "wall_s": round(wall, 3),
           "model": last.get("model"), "usage": sum_usage(c.get("usage") for c in calls), "trace": trace_rel,
           "meta": {"live_model": args.provider in ("claude", "ollama"), "model_calls": len(calls), "failure_class": failure,
                    "prompt_version": last.get("prompt_version"), "request_ids": [c.get("request_id") for c in calls if c.get("request_id")],
                    "checks": checks, "output": output}}
    if judge_result is not None:
        failed = [c for c in judge_result["criteria"] if c["verdict"] == "fail"]
        row["judge_model"] = judge_result.get("model")
        row["judge_usage"] = judge_result.get("usage")
        row["explanation"] = {"judge": " | ".join(f"{c['id']} FAIL: {c['reason']}" for c in failed) or judge_result.get("skipped") or "all criteria pass"}
        row["meta"]["judge_criteria"] = judge_result["criteria"]
    return row


# ---------- pytest-mapped cases ----------

def run_pytest_cases(cases):
    if not cases:
        return {}
    xml = os.path.join(tempfile.mkdtemp(prefix="beontrack-eval-"), "junit.xml")
    node_ids = [f"tests/test_api.py::{c['test']}" for c in cases]
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={xml}", *node_ids],
                          cwd=BACKEND, capture_output=True, text=True, env={**os.environ, "AI_TRACE": "off"})
    outcome = {}
    if os.path.exists(xml):
        for tc in ET.parse(xml).getroot().iter("testcase"):
            bad = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
            outcome[tc.get("name")] = (bad is None, None if bad is None else (bad.get("message") or "")[:500])
    rows = {}
    for c in cases:
        ok, detail = outcome.get(c["test"], (False, "test did not run: " + proc.stdout[-300:]))
        rows[c["id"]] = {"prompt_id": c["id"], "rep": 0, "prompt": f"{c['scenario']}\nExpected: {c['assertion']}", "tags": ["pytest", "api"],
                         "status": "ok", "stop_reason": None, "grade": {"pass": int(ok), "checks": int(ok), "judge": None},
                         "latency_s": 0.0, "model": "code", "meta": {"test": c["test"], "live_model": False,
                                                                     "checks": [{"check": "pytest", "passed": ok, "detail": detail}]}}
    return rows


# ---------- reporting ----------

def wilson(passed, n, z=1.96):
    if not n:
        return None
    p = passed / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, 100 * (centre - half)), 1), round(min(100.0, 100 * (centre + half)), 1)]


def cost(model, usage):
    if model not in PRICES or not usage:
        return 0.0
    pin, pout = PRICES[model]
    return (usage.get("input_tokens", 0) * pin + usage.get("output_tokens", 0) * pout +
            usage.get("cache_creation_input_tokens", 0) * pin * 1.25 + usage.get("cache_read_input_tokens", 0) * pin * 0.1) / 1e6


def _extra_prompt_versions(pv):
    from app.ai import appraisal_agent, goal_plan_ai, goal_suggest, guide, hr_docs, nudge, work_summary
    return {"work_summary": pv(work_summary.SYSTEM_PROMPT), "guide_plan": pv(guide.PLAN_PROMPT), "guide_answer": pv(guide.ANSWER_PROMPT), "guide_quiz": pv(guide.QUIZ_PROMPT),
            "reminder_draft": pv(nudge.DRAFT_PROMPT), "reminder_rank": pv(nudge.RANK_PROMPT), "reminder_summary": pv(nudge.SUMMARY_PROMPT),
            "agent": pv(appraisal_agent.PROMPT), "hr_docs_answer": pv(hr_docs.PROMPT), "hr_docs_search": pv(hr_docs.EXPAND_PROMPT),
            "goal_suggest": pv(goal_suggest.PROMPT), "goal_assign": pv(goal_suggest.ASSIGN_PROMPT), "goal_plan": pv(goal_plan_ai.PLAN_PROMPT),
            "goal_details": pv(goal_plan_ai.DETAILS_PROMPT)}


def summarise(rows, errors, cases, args, model_name, out_dir, started_at):
    def rate(sel):
        n = len(sel)
        p = sum(r["grade"]["pass"] for r in sel)
        return {"passed": p, "executed": n, "pass_rate": round(100 * p / n, 1) if n else None, "ci95": wilson(p, n)}

    ok_rows = [r for r in rows if r["status"] == "ok"]
    model_rows = [r for r in ok_rows if r["tags"][0] in MODEL_FLOWS]
    judged = [r for r in model_rows if r["grade"]["judge"] is not None]
    refusal_rows = [r for r in ok_rows if "refusal" in r["tags"] or "injection" in r["tags"]]
    failures = [r for r in rows if not r["grade"]["pass"]]
    model_cost = sum(cost(r.get("model"), r.get("usage")) for r in rows)
    judge_cost = sum(cost(r.get("judge_model"), r.get("judge_usage")) for r in rows)
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip() or None
    except OSError:
        commit = None
    from app.ai import coach as coach_ai
    from app.ai import self_appraisal
    from app.ai.tracing import prompt_version
    import judge as judge_mod

    live = args.provider in ("claude", "ollama")
    return {
        "run_at": started_at, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": commit,
        "provider": args.provider, "model": model_name, "variant": args.variant, "reps": args.reps,
        "judge": {"enabled": args.judge_on, "model": judge_mod.model() if args.judge_on else None},
        "prompt_versions": {"self_appraisal": prompt_version(self_appraisal.SYSTEM_PROMPT), "coach": prompt_version(coach_ai.SYSTEM_PROMPT),
                            **_extra_prompt_versions(prompt_version)},
        "total_cases": len(cases), "automated_cases": sum(bool(c.get("automated")) for c in cases),
        "overall": rate(ok_rows), "live_model_cases": rate(model_rows),
        "judge_agreement": {"judged": len(judged), "checks_and_judge_agree": sum(r["grade"]["checks"] == r["grade"]["judge"] for r in judged)},
        "refusal_and_injection_cases": rate(refusal_rows),
        "by_flow": {f: rate([r for r in ok_rows if r["tags"][0] == f]) for f in (*MODEL_FLOWS, "guard", "stub", "pytest")},
        "truncated": sum(r["status"] == "truncated" for r in rows),
        "errors": {"total": len(errors), "by_class": {k: sum(e["failure_class"] == k for e in errors) for k in sorted({e["failure_class"] for e in errors})}},
        "derived_cost_usd": {"model": round(model_cost, 4), "judge": round(judge_cost, 4)},
        "tokens": {"model": sum_usage(r.get("usage") for r in rows), "judge": sum_usage(r.get("judge_usage") for r in rows)},
        "failures": [{"id": r["prompt_id"], "rep": r["rep"], "flow": r["tags"][0], "failure_class": r["meta"].get("failure_class"),
                      "failed_checks": [f"{c['check']}: {c['detail']}" for c in r["meta"]["checks"] if not c["passed"]],
                      "judge": r.get("explanation", {}).get("judge") if r["grade"].get("judge") == 0 else None, "trace": r.get("trace")}
                     for r in failures],
        "warning": (None if live else
                    "Recorded answers replayed through BeOnTrack's real code; no model was called during this run. Source: "
                    + json.dumps(getattr(sys.modules[__name__], "_REPLAY_SOURCE", {})) if args.provider == "replay" else
                    f"Provider '{args.provider}' is offline: this run checks the harness only and is not an eval result."),
        "out_dir": _rel(out_dir),
    }


def _rel(path):
    try:
        return os.path.relpath(path, os.path.join(HERE, ".."))
    except ValueError:  # different drive on Windows
        return path


def write_markdown(summary, rows, path):
    L = [f"# Eval run: {summary['provider']} / {summary['model']} ({summary['variant']})", "",
         f"Run at {summary['run_at']} UTC. Judge: {summary['judge']['model'] or 'off'}. Prompt versions: "
         + ", ".join(f"{k} `{v}`" for k, v in summary["prompt_versions"].items()) + ".", ""]
    if summary["warning"]:
        L += [f"> {summary['warning']}", ""]
    def line(name, r):
        ci = f" (95% CI {r['ci95'][0]}-{r['ci95'][1]}%)" if r["ci95"] else ""
        return f"| {name} | {r['passed']}/{r['executed']} | {r['pass_rate']}%{ci} |"
    L += ["| Slice | Passed | Pass rate |", "|---|---|---|", line("All executed cases", summary["overall"]),
          line("Live-model cases", summary["live_model_cases"]), line("Refusal and injection cases", summary["refusal_and_injection_cases"])]
    L += [line(f"Flow: {k}", v) for k, v in summary["by_flow"].items() if v["executed"]]
    L += ["", f"Errors (not scored): {summary['errors']['total']} {summary['errors']['by_class'] or ''}. Truncated: {summary['truncated']}.",
          f"Derived cost: model ${summary['derived_cost_usd']['model']}, judge ${summary['derived_cost_usd']['judge']}.", "",
          "| Case | Flow | Result | Checks | Judge | Latency s | Trace |", "|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["prompt_id"], r["rep"])):
        j = {None: "-", 1: "pass", 0: "FAIL"}[r["grade"]["judge"]]
        L.append(f"| {r['prompt_id']} | {r['tags'][0]} | {'pass' if r['grade']['pass'] else 'FAIL'} | {'pass' if r['grade']['checks'] else 'FAIL'} | {j} | {r['latency_s']} | {r.get('trace') or ''} |")
    if summary["failures"]:
        L += ["", "## Failures", ""]
        for f in summary["failures"]:
            L.append(f"- **{f['id']}** ({f['flow']}){' ' + f['failure_class'] if f['failure_class'] else ''}: "
                     + "; ".join(f["failed_checks"]) + (f" Judge: {f['judge']}" if f["judge"] else "") + (f" Trace: `{f['trace']}`" if f["trace"] else ""))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")


def write_state(flow_dir):
    state = {"metrics": [{"id": "pass", "label": "Pass", "kind": "binary"}, {"id": "checks", "label": "Checks", "kind": "binary"},
                         {"id": "judge", "label": "LLM judge", "kind": "binary"}],
             "perf_fields": [{"id": "latency_s", "label": "Latency", "unit": "s"}, {"id": "cost_usd", "label": "Cost", "unit": "$"}]}
    with open(os.path.join(flow_dir, "_state.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)


# ---------- main ----------

def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", choices=["fake", "null", "bad", "replay", "claude", "ollama"], help="default: MODEL_PROVIDER from the environment/.env, but live providers (claude, ollama) must be passed explicitly")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--flows", help="comma-separated flows: self_appraisal,coach,guard,stub,pytest")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--variant", default="baseline", help="results folder name: baseline, v1, v2, ... (or any name for ad-hoc runs)")
    ap.add_argument("--judge", choices=["auto", "on", "off"], default="auto", help="auto = on for live providers")
    ap.add_argument("--timeout-s", type=float, default=300.0, help="wall-clock ceiling per case")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--resume", action="store_true", help="keep finished (case, rep) rows and run only the rest")
    ap.add_argument("--out-dir", help="override the results folder (tests use this)")
    ap.add_argument("--cases-file")
    ap.add_argument("--judge-selftest", action="store_true")
    ap.add_argument("--replay-dir", default=os.path.join(HERE, "replays", "claude-code"), help="recorded answers for --provider replay")
    ap.add_argument("--export-prompts", action="store_true", help="write the exact model prompts for every model case to <replay-dir>/prompts")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.provider and args.provider not in ("null", "bad", "replay"):
        os.environ["MODEL_PROVIDER"] = args.provider
    from app.config import reset_settings, settings
    reset_settings()
    if not args.provider and settings().model_provider in ("claude", "ollama"):
        # The app now defaults to Claude; a live eval run costs money, so it must be asked for by name.
        sys.exit(f"MODEL_PROVIDER is '{settings().model_provider}'. Live eval runs must be explicit: "
                 "pass --provider claude or --provider ollama (or --provider fake / replay for a free run).")
    args.provider = args.provider or settings().model_provider
    live = args.provider in ("claude", "ollama")
    args.judge_on = args.judge == "on" or (args.judge == "auto" and live)

    if args.judge_selftest:
        import judge as judge_mod
        res = judge_mod.self_test()
        for r in res:
            print(f"  {r['negative']:15} judge failed it: {r['judge_failed_it']}  ({r['model']}, {r['usage']})")
        print("Judge self-test", "PASSED" if all(r["judge_failed_it"] for r in res) else "FAILED")
        return 0 if all(r["judge_failed_it"] for r in res) else 1

    cases = load_cases(args.cases_file)
    if args.export_prompts:
        export_prompts(cases, args.replay_dir)
        return 0
    selected = [c for c in cases if c.get("automated") and c.get("flow")]
    if args.only:
        want = {x.strip() for x in args.only.split(",")}
        selected = [c for c in selected if c["id"] in want]
    if args.flows:
        flows = {x.strip() for x in args.flows.split(",")}
        selected = [c for c in selected if c["flow"] in flows]

    flow_dir = os.path.join(HERE, "results", args.provider)
    out_dir = args.out_dir or os.path.join(flow_dir, args.variant)
    results_path, errors_path = os.path.join(out_dir, "results.jsonl"), os.path.join(out_dir, "errors.jsonl")
    if os.path.exists(results_path) and not args.resume:
        if live:
            sys.exit(f"{out_dir} already has results. Pass --resume to finish that run, or a new --variant (for example v1).")
        shutil.rmtree(out_dir)
    os.makedirs(os.path.join(out_dir, "traces"), exist_ok=True)
    if not args.out_dir:
        write_state(flow_dir)

    done = set()
    if args.resume and os.path.exists(results_path):
        with open(results_path, encoding="utf-8") as f:
            done = {(r["prompt_id"], r["rep"]) for r in map(json.loads, f)}

    provider = make_provider(args.provider, args)
    globals()["_REPLAY_SOURCE"] = getattr(provider, "source", {})
    model_name = {"claude": settings().claude_model, "ollama": settings().ollama_model,
                  "replay": getattr(provider, "source", {}).get("model", "recorded")}.get(args.provider, f"{args.provider} (offline)")
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lock = threading.Lock()

    def append(path, row):
        with lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, default=str) + "\n")

    pytest_cases = [c for c in selected if c["flow"] == "pytest" and (c["id"], 0) not in done]
    for row in run_pytest_cases(pytest_cases).values():
        append(results_path, row)

    jobs = [(c, rep) for c in selected if c["flow"] != "pytest" for rep in range(args.reps) if (c["id"], rep) not in done]
    print(f"Running {len(jobs)} case-reps on provider={args.provider} model={model_name} judge={'on' if args.judge_on else 'off'} -> {out_dir}")
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(run_one, c, rep, provider, args, out_dir): (c, rep) for c, rep in jobs}
        for fut in as_completed(futures):
            c, rep = futures[fut]
            try:
                row = fut.result()
                append(results_path, row)
                print(f"  {c['id']} rep{rep} {'pass' if row['grade']['pass'] else 'FAIL'}  {c['scenario'][:70]}")
            except HarnessError as e:
                append(errors_path, {"prompt_id": c["id"], "rep": rep, "failure_class": e.failure_class, "error": str(e),
                                     "model": next((x.get("model") for x in e.calls if x.get("model")), None),
                                     "usage": sum_usage(x.get("usage") for x in e.calls), "at": datetime.now(timezone.utc).isoformat()})
                print(f"  {c['id']} rep{rep} ERROR {e.failure_class}: {e}")
            except Exception as e:  # harness bug: record it, never score it
                append(errors_path, {"prompt_id": c["id"], "rep": rep, "failure_class": "harness_error", "error": f"{type(e).__name__}: {e}",
                                     "at": datetime.now(timezone.utc).isoformat()})
                print(f"  {c['id']} rep{rep} ERROR harness_error: {type(e).__name__}: {e}")

    rows = [json.loads(x) for x in open(results_path, encoding="utf-8")] if os.path.exists(results_path) else []
    finished = {(r["prompt_id"], r["rep"]) for r in rows}
    errors = [json.loads(x) for x in open(errors_path, encoding="utf-8")] if os.path.exists(errors_path) else []
    errors = [e for e in errors if (e["prompt_id"], e["rep"]) not in finished]  # a later success supersedes an error
    summary = summarise(rows, errors, cases, args, model_name, out_dir, started_at)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    write_markdown(summary, rows, os.path.join(out_dir, "summary.md"))
    if not args.out_dir:
        os.makedirs(os.path.join(HERE, "reports"), exist_ok=True)
        hist = os.path.join(HERE, "reports", f"eval-{args.provider}-{args.variant}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
        with open(hist, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

    o, m = summary["overall"], summary["live_model_cases"]
    print(f"\n{o['passed']}/{o['executed']} executed cases passed ({o['pass_rate']}%, 95% CI {o['ci95']}). "
          f"Model cases: {m['passed']}/{m['executed']}. Errors: {summary['errors']['total']}. Not automated: "
          f"{summary['total_cases'] - summary['automated_cases']}.")
    if summary["warning"]:
        print("NOTE:", summary["warning"])
    for f in summary["failures"]:
        print(f"  FAIL {f['id']}: " + "; ".join(f["failed_checks"])[:200] + (f" | judge: {f['judge'][:160]}" if f["judge"] else ""))
    print(f"Summary: {os.path.join(out_dir, 'summary.md')}")
    return summary


if __name__ == "__main__":
    main()
