"""Reopened Jira issues: notice for the employee and their manager on Home; either can unlink; the notice clears for both."""
import json

from app import config

from .conftest import login


def _items(client):
    return client.get("/api/jira/reopened").json()["items"]


def test_employee_and_manager_both_see_a_reopened_issue(client):
    login(client, "employee.demo")
    mine = _items(client)
    assert [(i["key"], i["mine"], i["status"]) for i in mine] == [("CONN-115", True, "Reopened")]
    assert mine[0]["goal_type"] == "Customer Success" and mine[0]["owner"]["name"] == "Employee Demo"
    login(client, "manager.demo")
    team = _items(client)
    assert [(i["key"], i["mine"], i["owner"]["name"]) for i in team] == [("CONN-115", False, "Employee Demo")]
    for other in ("priya.demo", "hr.demo"):  # a teammate and HR do not get the notice
        login(client, other)
        assert _items(client) == []


def test_manager_unlinks_and_the_notice_clears_for_both(client):
    login(client, "manager.demo")
    link_id = _items(client)[0]["link_id"]
    assert client.delete(f"/api/goal-jira-links/{link_id}").status_code == 200
    assert _items(client) == []
    login(client, "employee.demo")
    assert _items(client) == []
    goals = client.get("/api/goals").json()
    assert not any("CONN-115" in str(g) for g in goals)
    login(client, "manager.demo")
    acts = client.get("/api/users/me/activity").json()
    assert any(a["text"] == "Unlinked CONN-115 because it was reopened in Jira" for a in acts)


def test_employee_unlinks_and_the_notice_clears_for_the_manager(client):
    login(client, "employee.demo")
    link_id = _items(client)[0]["link_id"]
    assert client.delete(f"/api/goal-jira-links/{link_id}").status_code == 200
    login(client, "manager.demo")
    assert _items(client) == []


def test_manager_cannot_unlink_work_that_was_not_reopened(client):
    login(client, "employee.demo")
    other = next(i for i in client.post("/api/jira/issues/search").json()["issues"] if i["key"] == "CONN-101")
    login(client, "manager.demo")
    assert client.delete(f"/api/goal-jira-links/{other['link_id']}").status_code == 403
    login(client, "employee.demo")
    reopened_id = _items(client)[0]["link_id"]
    login(client, "priya.demo")  # neither the owner nor the manager
    assert client.delete(f"/api/goal-jira-links/{reopened_id}").status_code == 404


def test_notice_clears_when_jira_resolves_the_issue_again(client, monkeypatch, tmp_path):
    login(client, "employee.demo")
    assert _items(client)
    data = json.load(open(config.settings().mock_jira_file, encoding="utf-8"))
    for issue in data["issues"]:
        if issue["key"] == "CONN-115":
            issue["fields"]["status"] = {"name": "Done"}
            issue["fields"]["resolutiondate"] = "2026-12-21T09:00:00.000+0000"
    fixed = tmp_path / "jira.json"
    fixed.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("MOCK_JIRA_FILE", str(fixed))
    config.reset_settings()
    assert _items(client) == []


def test_work_linked_while_in_progress_is_not_reopened(client):
    login(client, "employee.demo")
    keys = {i["key"] for i in _items(client)}
    assert "CONN-181" not in keys  # linked while in progress and still open: not a reopen


def test_jira_unavailable_shows_no_notice(client, monkeypatch):
    monkeypatch.setenv("MOCK_JIRA_FILE", "does-not-exist.json")
    config.reset_settings()
    login(client, "employee.demo")
    r = client.get("/api/jira/reopened").json()
    assert r["available"] is False and r["items"] == []


def test_quick_recheck_needs_no_jira_and_reflects_unlink_at_once(client, monkeypatch):
    login(client, "employee.demo")
    link_id = _items(client)[0]["link_id"]  # the full check on Home load stores the reopened state
    monkeypatch.setenv("MOCK_JIRA_FILE", "does-not-exist.json")  # Jira down: the quick re-check must not need it
    config.reset_settings()
    login(client, "manager.demo")
    quick = client.get("/api/jira/reopened?refresh=false").json()
    assert quick["available"] and [i["link_id"] for i in quick["items"]] == [link_id]
    login(client, "employee.demo")
    assert client.delete(f"/api/goal-jira-links/{link_id}").status_code == 200
    login(client, "manager.demo")  # the manager's open Home drops it on the next quick re-check
    assert client.get("/api/jira/reopened?refresh=false").json()["items"] == []


def test_cleared_list_names_who_really_unlinked(client):
    login(client, "employee.demo")
    link_id = _items(client)[0]["link_id"]
    assert client.delete(f"/api/goal-jira-links/{link_id}").status_code == 200  # the employee unlinks it themselves
    own = client.get("/api/jira/reopened?refresh=false").json()["cleared"]
    assert [(c["key"], c["by"]["name"], c["by_me"]) for c in own] == [("CONN-115", "Employee Demo", True)]
    login(client, "manager.demo")
    seen = client.get("/api/jira/reopened?refresh=false").json()["cleared"]
    assert [(c["key"], c["by"]["name"], c["by_me"]) for c in seen] == [("CONN-115", "Employee Demo", False)]
    login(client, "priya.demo")  # outside the scope: nothing about it
    assert client.get("/api/jira/reopened?refresh=false").json()["cleared"] == []


def test_cleared_list_when_the_manager_unlinks(client):
    login(client, "manager.demo")
    link_id = _items(client)[0]["link_id"]
    client.delete(f"/api/goal-jira-links/{link_id}")
    login(client, "employee.demo")
    seen = client.get("/api/jira/reopened?refresh=false").json()["cleared"]
    assert [(c["by"]["name"], c["by_me"], c["owner_is_me"]) for c in seen] == [("Manager Demo", False, True)]
