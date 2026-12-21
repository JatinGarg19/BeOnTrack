"""AI goal suggestions: skill file is used, output is validated, rules fall back, nothing is linked."""
import pytest

from app.ai import goal_suggest
from app.ai.nudge import NudgeFailed
from app.ai.provider import FakeProvider, ModelUnavailable

from .conftest import login

GOALS = [
    {"goal_id": 1, "goal_type": "Customer Success", "title": "Improve connector reliability", "success_criteria": "Fewer repeat integration issues"},
    {"goal_id": 2, "goal_type": "Organization Goals", "title": "Share connector knowledge", "success_criteria": "Knowledge guide published; one new team member mentored"},
    {"goal_id": 3, "goal_type": "Personal Goals", "title": "Security learning path", "success_criteria": "Complete the REST API security course"},
]


class _Canned:
    name = "canned"
    last_call: dict = {}

    def __init__(self, out):
        self.out, self.systems = out, []

    def complete_json(self, system, user, schema, context=None):
        self.systems.append(system)
        return self.out


def test_skill_file_is_in_the_prompt(tmp_path, monkeypatch):
    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: x\n---\nUNIQUE-TEAM-RULE: tickets about badges are Customer Success.", encoding="utf-8")
    monkeypatch.setenv("GOAL_SKILL_FILE", str(f))
    p = _Canned({"suggestions": []})
    goal_suggest.suggest(p, {"key": "CONN-1", "summary": "badge thing"}, GOALS)
    assert "UNIQUE-TEAM-RULE" in p.systems[0] and "name: x" not in p.systems[0]
    f.write_text("NEW-RULE", encoding="utf-8")  # edits apply without a restart
    import os
    os.utime(f, (f.stat().st_atime + 5, f.stat().st_mtime + 5))
    goal_suggest.suggest(p, {"key": "CONN-1", "summary": "badge thing"}, GOALS)
    assert "NEW-RULE" in p.systems[1]


def test_default_skill_file_ships():
    assert "Customer Success" in goal_suggest.load_skill() and "Future Goals" in goal_suggest.load_skill()


def test_unknown_goal_ids_and_bad_reasons_are_dropped():
    out = {"suggestions": [
        {"goal_id": 99, "confidence": "high", "reason": "Invented goal."},
        {"goal_id": 1, "confidence": "high", "reason": "Customer Success: retry bug."},
        {"goal_id": 2, "confidence": "low", "reason": "This person should get a promotion."},
        {"goal_id": 1, "confidence": "low", "reason": "Duplicate."}]}
    got = goal_suggest.suggest(_Canned(out), {"key": "CONN-1", "summary": "retry bug"}, GOALS)
    assert [g["goal_id"] for g in got] == [1]


def test_unusable_output_raises():
    with pytest.raises(NudgeFailed):
        goal_suggest.suggest(_Canned({"suggestions": [{"goal_id": 99, "confidence": "high", "reason": "x"}]}), {"key": "CONN-1", "summary": "s"}, GOALS)


def test_rules_pick_the_right_type():
    top = lambda s, t="Task": goal_suggest.rule_based({"summary": s, "issue_type": t}, GOALS)[0]["goal_id"]
    assert top("Handle 429 errors in the badge client", "Story") == 1
    assert top("Write the connector knowledge-sharing guide") == 2
    assert top("Complete REST API security course") == 3
    assert goal_suggest.rule_based({"summary": "zzz qqq", "issue_type": "Task"}, GOALS) == []


def test_endpoint_returns_suggestions_and_links_nothing(client):
    login(client, "employee.demo")
    before = client.get("/api/goals").json()
    r = client.post("/api/jira/issues/CONN-129/suggest-goal")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "ai" and body["suggestions"]
    assert {"goal_id", "goal_type", "goal", "confidence", "reason"} <= set(body["suggestions"][0])
    assert client.get("/api/goals").json() == before  # nothing linked
    assert client.post("/api/jira/issues/CONN-150/suggest-goal").status_code == 404  # not visible to this user


def test_endpoint_falls_back_to_rules_when_model_is_down(client, monkeypatch):
    def down(*a, **k):
        raise ModelUnavailable("down")
    monkeypatch.setattr(FakeProvider, "complete_json", down)
    login(client, "employee.demo")
    r = client.post("/api/jira/issues/CONN-129/suggest-goal").json()
    assert r["source"] == "rules" and r["suggestions"]
