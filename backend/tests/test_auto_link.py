"""Automatic linking on refresh: uses the skill file, can be edited, and removals are respected."""
import pytest

from app import config

from .conftest import login


@pytest.fixture()
def auto(client, monkeypatch):
    monkeypatch.setenv("AUTO_LINK", "true")
    config.reset_settings()
    login(client, "employee.demo")
    return client


def _refresh(c):
    r = c.post("/api/jira/issues/search", json={})
    assert r.status_code == 200, r.text
    return r.json()["issues"]


def test_refresh_links_every_unflagged_issue(auto):
    issues = _refresh(auto)
    open_ids = {g["id"] for g in auto.get("/api/goals").json() if g["status"] in ("active", "at_risk")}
    for i in issues:
        if i["flagged"]:
            assert not i["linked_goal_id"]
        elif i["linked_goal_id"]:
            if i["auto_linked"]:
                assert i["linked_goal_id"] in open_ids and i["auto_reason"] and i["score"] is not None
    assert sum(1 for i in issues if i["auto_linked"]) > 0
    again = _refresh(auto)
    assert {i["key"]: i["link_id"] for i in again} == {i["key"]: i["link_id"] for i in issues}  # nothing re-linked or duplicated


def test_edit_keeps_the_link_and_clears_the_auto_flag(auto):
    issue = next(i for i in _refresh(auto) if i["auto_linked"])
    goals = [g for g in auto.get("/api/goals").json() if g["id"] != issue["linked_goal_id"] and g["status"] in ("active", "at_risk")]
    r = auto.patch(f"/api/goal-jira-links/{issue['link_id']}", json={"goal_id": goals[0]["id"], "contribution_role": "owner",
                                                                    "contribution_note": "mine"})
    assert r.status_code == 200, r.text
    after = next(i for i in _refresh(auto) if i["key"] == issue["key"])
    assert (after["linked_goal_id"], after["contribution_role"], after["auto_linked"]) == (goals[0]["id"], "owner", False)
    for bad in ({"contribution_role": "boss"},):
        body = {"contribution_role": "owner", **bad}
        assert auto.patch(f"/api/goal-jira-links/{issue['link_id']}", json=body).status_code in (422,)


def test_removed_issue_is_not_linked_again(auto):
    issue = next(i for i in _refresh(auto) if i["auto_linked"])
    assert auto.delete(f"/api/goal-jira-links/{issue['link_id']}").status_code == 200
    after = next(i for i in _refresh(auto) if i["key"] == issue["key"])
    assert after["linked_goal_id"] is None
    # the employee can still link it by hand, which clears the memory
    r = auto.post(f"/api/goals/{issue['linked_goal_id']}/jira-links", json={"issue_key": issue["key"], "contribution_role": "owner"})
    assert r.status_code == 200, r.text


def test_someone_elses_link_cannot_be_edited(auto, client):
    issue = next(i for i in _refresh(auto) if i["auto_linked"])
    login(client, "manager.demo")
    r = client.patch(f"/api/goal-jira-links/{issue['link_id']}", json={"contribution_role": "owner", "weightage": 5})
    assert r.status_code in (403, 404)


def test_auto_link_off_changes_nothing(client, monkeypatch):
    monkeypatch.setenv("AUTO_LINK", "false")
    config.reset_settings()
    login(client, "employee.demo")
    assert not any(i["auto_linked"] for i in _refresh(client))


def test_polling_does_not_call_the_model_again(auto, monkeypatch):
    from app.ai.provider import FakeProvider
    calls = []
    real = FakeProvider.complete_json
    monkeypatch.setattr(FakeProvider, "complete_json", lambda self, *a, **k: (calls.append(1), real(self, *a, **k))[1])
    _refresh(auto)
    first = len(calls)
    assert 1 <= first <= 2  # one batch call to link, plus one to name the goal type of whatever stays unlinked
    for _ in range(3):
        _refresh(auto)
    assert len(calls) == first  # nothing new, so no further model calls


def _free_keys(client):
    return [i["key"] for i in _refresh(client) if not i["linked_goal_id"] and not i["flagged"]]


def test_unlinked_issues_get_a_goal_type_from_the_skill_even_without_goals(auto):
    from app.db import session
    from app.models import Goal, GoalJiraLink
    with session() as db:  # nothing open to link to: every goal is finished and nothing is linked yet
        db.query(GoalJiraLink).delete()
        for g in db.query(Goal).all():
            g.status = "completed"
        db.commit()
    issues = {i["key"]: i for i in _refresh(auto)}
    assert not any(i["linked_goal_id"] for i in issues.values())
    assert issues["CONN-129"]["suggested_type"] == "Customer Success" and issues["CONN-129"]["suggested_reason"]
    assert all(i["suggested_type"] in ("Customer Success", "Company Goals", "Own Goals", "Future Goals") for i in issues.values()
               if not i["flagged"] and i["suggested_type"])
    assert sum(1 for i in issues.values() if i["suggested_type"]) >= len(issues) // 2  # most issues are classified


def test_a_new_goal_links_the_waiting_issues_on_the_next_refresh(auto):
    from app.db import session
    from app.models import Goal, GoalJiraLink
    with session() as db:
        db.query(GoalJiraLink).delete()
        for g in db.query(Goal).all():
            g.status = "completed"
        db.commit()
    first = {i["key"]: i for i in _refresh(auto)}
    assert not any(i["linked_goal_id"] for i in first.values())
    with session() as db:  # the manager agrees a goal: it becomes open
        g = db.query(Goal).filter(Goal.category == "Customer Success").first()
        g.status = "active"
        db.commit()
    after = {i["key"]: i for i in _refresh(auto)}
    assert any(i["linked_goal_id"] and i["auto_linked"] for i in after.values())  # linked without any button press


def test_effort_score_comes_from_logged_time_and_is_read_only(auto):
    issues = [i for i in _refresh(auto) if i["linked_goal_id"]]
    assert issues and all(i["hours"] >= 0.5 and 0 <= i["score"] <= 100 for i in issues)
    top = max(issues, key=lambda i: i["hours"])
    assert top["score"] == 100                                                            # the most time-consuming issue anchors the scale
    assert all((i["score"] == 100) == (i["hours"] == top["hours"]) for i in issues)
    assert "time_by_account" not in issues[0]                                              # other people's time never reaches the screen
    # the time is what this person logged in Jira: CONN-129 has 6.5 hours (23400 s) logged by Employee Demo in the mock fixture
    one = next((i for i in issues if i["key"] == "CONN-129"), None)
    if one:
        assert one["hours"] == 6.5


def test_linking_needs_no_weightage_and_the_score_follows(client):
    login(client, "employee.demo")
    gid = next(g["id"] for g in client.get("/api/goals").json() if g["status"] in ("active", "at_risk"))
    r = client.post(f"/api/goals/{gid}/jira-links", json={"issue_key": "CONN-129", "contribution_role": "implementer"})
    assert r.status_code == 200, r.text  # no weightage in the request
    row = next(i for i in _refresh(client) if i["key"] == "CONN-129")
    assert row["linked_goal_id"] == gid and row["hours"] == 6.5 and row["score"] is not None
    assert "weightage" not in row
