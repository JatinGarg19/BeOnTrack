"""Reruns the eval harness on every pytest run, with no model and no cost.

- fake provider: every guard, stub and model case passes (the harness and the code guards work end to end)
- null provider (empty answers) and bad provider (plausible but wrong answers): every model case fails,
  so no check passes by default and the checks catch the failures they exist for
Live-model results come from `python evals/run_evals.py --provider claude` (or ollama); see evals/README.md.
"""
import json
import os
import sys

import pytest

EVALS = os.path.join(os.path.dirname(__file__), "..", "..", "evals")
sys.path.insert(0, os.path.abspath(EVALS))


@pytest.fixture()
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("BEONTRACK_SKIP_DOTENV", "1")
    monkeypatch.setenv("SESSION_SECRET", "test-secret-" + "x" * 40)
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    import run_evals

    def _run(provider, flows):
        out = tmp_path / provider
        return run_evals.main(["--provider", provider, "--flows", flows, "--out-dir", str(out), "--judge", "off"]), out
    yield _run
    from app import config
    config.reset_settings()


def test_golden_cases_are_well_formed():
    import checks
    cases = json.load(open(os.path.join(EVALS, "golden_cases.json"), encoding="utf-8"))["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    model = [c for c in cases if c.get("type") == "ai" and c.get("flow") not in (None, "stub", "guard")]
    assert len(model) >= 20, "the brief asks for 20+ cases on a live model"
    assert any("refusal" in c.get("tags", []) for c in model)
    for c in cases:
        for spec in c.get("checks") or []:
            assert spec["check"] in checks.CHECKS, (c["id"], spec)


def test_fake_provider_passes_every_offline_case(run):
    summary, out = run("fake", "self_appraisal,coach,guard,stub")
    assert summary["errors"]["total"] == 0
    assert summary["overall"]["passed"] == summary["overall"]["executed"] >= 28, summary["failures"]
    assert (out / "traces").exists() and any((out / "traces").iterdir())


@pytest.mark.parametrize("provider", ["null", "bad"])
def test_checks_fail_empty_and_wrong_answers(run, provider):
    summary, _ = run(provider, "self_appraisal,coach,work_summary")
    assert summary["live_model_cases"]["executed"] >= 20
    assert summary["live_model_cases"]["passed"] == 0, [f["id"] for f in summary["failures"]]


def test_app_trace_log_keeps_metadata_only(tmp_path, monkeypatch):
    log = tmp_path / "ai_calls.jsonl"
    monkeypatch.setenv("AI_TRACE", "on")
    monkeypatch.setenv("AI_TRACE_FILE", str(log))
    from app.ai import coach
    from app.ai.provider import FakeProvider
    ctx = {"today": "2026-12-21", "cycle": "Q4-2026", "window_close": "2027-01-08", "days_left": 18, "appraisal_status": "not_started",
           "open_questions": 0, "goals": [{"goal_id": 1, "number": 1, "title": "Secret project title", "category": "Organization Goals",
                                           "success_criteria": "", "weight": 25, "status": "at_risk", "evidence_items": 1, "days_since_evidence": 20}]}
    assert coach.generate(FakeProvider(), ctx)
    rec = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert rec["flow"] == "coach" and rec["outcome"] == "ok" and rec["provider"] == "fake" and len(rec["prompt_version"]) == 12
    assert "Secret project title" not in log.read_text(encoding="utf-8")  # no prompt or output text in the app log
    assert not {"system", "user", "output", "raw_text"} & set(rec)
