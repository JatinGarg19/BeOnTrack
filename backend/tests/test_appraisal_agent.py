"""Self-appraisal agent: plan, call tools, observe, handle tool errors, save a draft only."""
import json

import pytest

from app.ai import appraisal_agent
from app.ai.provider import ModelUnavailable

from .conftest import login

CONTEXT = {"cycle": "Q4-2026", "excluded_flagged_issues": 0, "goals": [
    {"goal_id": 1, "title": "Reliability", "category": "Customer Success", "success_criteria": "Fewer repeat issues", "weight": 40,
     "status": "active", "evidence": [{"ref": "jira:CONN-101", "type": "jira_snapshot", "key": "CONN-101", "summary": "Add retry handling",
                                       "contribution_role": "implementer", "contribution_note": ""}]},
    {"goal_id": 2, "title": "Knowledge sharing", "category": "Company Goals", "success_criteria": "Guide published", "weight": 30,
     "status": "active", "evidence": [{"ref": "jira:CONN-121", "type": "jira_snapshot", "key": "CONN-121", "summary": "Write the guide",
                                       "contribution_role": "owner", "contribution_note": ""}]},
]}


def step(action, tool="", goal_id=None, plan=(), draft=()):
    return {"plan": list(plan), "action": action, "tool": tool, "args": {"goal_id": goal_id}, "draft": list(draft)}


class Script:
    """A provider that plays a fixed list of agent steps and records what it was shown."""
    name = "script"

    def __init__(self, steps):
        self.steps, self.seen = list(steps), []

    def complete_json(self, system, user, schema, context=None):
        self.seen.append(context)
        return self.steps.pop(0)


def finish(*goals):
    return step("finish", draft=[{"goal_id": g, "summary": "s", "claims": [{"text": f"claim {g}", "evidence_refs": [r]}], "questions": []}
                                 for g, r in goals])


def test_agent_plans_calls_tools_and_drafts():
    s = Script([step("call_tool", "get_my_goals", plan=["List goals", "Read evidence", "Draft"]),
                step("call_tool", "get_goal_evidence", 1), step("call_tool", "get_goal_evidence", 2),
                finish((1, "jira:CONN-101"), (2, "jira:CONN-121"))])
    drafts, trace = appraisal_agent.run(s, CONTEXT)
    assert trace["plan"] == ["List goals", "Read evidence", "Draft"] and trace["result"] == "draft"
    assert [x["tool"] for x in trace["steps"]] == ["get_my_goals", "get_goal_evidence", "get_goal_evidence", "finish"]
    assert all(c["label"] == "verified" for d in drafts for c in d["claims"])
    # each step after the first sees the tool results so far (observe)
    assert s.seen[1]["observations"][0]["tool"] == "get_my_goals" and len(s.seen[3]["observations"]) == 3


def test_agent_recovers_from_tool_errors():
    s = Script([step("call_tool", "get_my_goals"),
                step("call_tool", "get_goal_evidence", 999),          # not the caller's goal
                step("call_tool", "delete_everything"),               # no such tool
                step("call_tool", "get_goal_evidence", None),         # missing argument
                step("call_tool", "get_goal_evidence", 1),
                finish((1, "jira:CONN-101"))])
    drafts, trace = appraisal_agent.run(s, CONTEXT)
    errors = [x for x in trace["steps"] if not x["ok"]]
    assert len(errors) == 3 and all(x["error"] == "tool error" for x in errors)
    shown = s.seen[-1]["observations"]
    assert "not one of your agreed goals" in shown[1]["error"] and "Unknown tool" in shown[2]["error"]
    assert drafts[0]["claims"][0]["label"] == "verified"


def test_agent_may_cite_only_evidence_it_read():
    # it read goal 1 only, then cites goal 2's evidence and an invented ref: both are kept but marked unverified
    s = Script([step("call_tool", "get_my_goals"), step("call_tool", "get_goal_evidence", 1),
                step("finish", draft=[{"goal_id": 1, "summary": "s", "questions": [], "claims": [
                    {"text": "real", "evidence_refs": ["jira:CONN-101"]}, {"text": "made up", "evidence_refs": ["jira:CONN-999"]}]},
                    {"goal_id": 2, "summary": "s", "questions": [], "claims": [{"text": "not read", "evidence_refs": ["jira:CONN-121"]}]},
                    {"goal_id": 77, "summary": "s", "questions": [], "claims": [{"text": "other person", "evidence_refs": []}]}])])
    drafts, _ = appraisal_agent.run(s, CONTEXT)
    labels = {c["text"]: c["label"] for d in drafts for c in d["claims"]}
    assert labels == {"real": "verified", "made up": "unverified", "not read": "unverified"}  # goal 77 dropped entirely


def test_agent_stops_after_two_invalid_steps():
    with pytest.raises(appraisal_agent.AgentFailed):
        appraisal_agent.run(Script([{"oops": 1}, {"action": "finish"}]), CONTEXT)


def test_agent_recovers_from_one_invalid_step():
    s = Script([{"oops": 1}, step("call_tool", "get_my_goals"), step("call_tool", "get_goal_evidence", 1), finish((1, "jira:CONN-101"))])
    drafts, trace = appraisal_agent.run(s, CONTEXT)
    assert trace["steps"][0] == {"step": 1, "tool": None, "ok": False, "error": "invalid step"} and drafts


def test_agent_has_a_step_limit():
    with pytest.raises(appraisal_agent.AgentFailed, match="did not finish"):
        appraisal_agent.run(Script([step("call_tool", "get_my_goals")] * (appraisal_agent.MAX_STEPS + 1)), CONTEXT)


def test_agent_lets_model_outages_through():
    class Down:
        name = "down"

        def complete_json(self, *a, **k):
            raise ModelUnavailable("offline")
    with pytest.raises(ModelUnavailable):
        appraisal_agent.run(Down(), CONTEXT)


def test_draft_endpoint_uses_the_agent_and_saves_a_draft_only(client):
    login(client, "employee.demo")
    ap = client.post("/api/appraisals/draft").json()
    assert ap["drafted_by"] == "agent" and ap["status"] == "draft"  # never submitted by the agent
    tools = [s["tool"] for s in ap["agent"]["steps"]]
    assert tools[0] == "get_my_goals" and tools[-1] == "finish" and "get_goal_evidence" in tools and ap["agent"]["plan"]
    trace = json.dumps(ap["agent"])
    for text in ("CONN-1", "retry", "summary"):  # metadata only: no record text in the trace
        assert text not in trace


def test_draft_endpoint_falls_back_when_the_agent_fails(client, monkeypatch):
    from app import api
    from app.ai.provider import FakeProvider

    class BadAgent(FakeProvider):
        def complete_json(self, system, user, schema, context=None):
            if "action" in schema["properties"]:
                return {"nonsense": True}  # every agent step is invalid
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: BadAgent())
    login(client, "employee.demo")
    ap = client.post("/api/appraisals/draft").json()
    assert ap["drafted_by"] == "single_call" and "fell back" in ap["agent"]["result"] and ap["status"] == "draft"


def test_draft_endpoint_returns_503_when_the_model_is_down(client, monkeypatch):
    from app import api

    class Down:
        name = "down"

        def complete_json(self, *a, **k):
            raise ModelUnavailable("offline")
    monkeypatch.setattr(api, "get_provider", lambda: Down())
    login(client, "employee.demo")
    assert client.post("/api/appraisals/draft").status_code == 503


def test_agent_can_be_switched_off(client, monkeypatch):
    from app import config
    monkeypatch.setenv("APPRAISAL_AGENT", "false")
    config.reset_settings()
    login(client, "employee.demo")
    ap = client.post("/api/appraisals/draft").json()
    assert ap["drafted_by"] == "single_call" and ap["agent"] is None
