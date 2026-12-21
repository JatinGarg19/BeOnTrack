"""HR's quarterly / yearly cycle switch: Apply to self, Apply to all, and read-only past cycles (cycles.py)."""
from .conftest import login, make_room

NEW_GOAL = {"title": "Write the on-call handbook", "category": "Organization Goals", "weight": 10}


def _apply(client, code, scope):
    return client.post("/api/hr/cycle/apply", json={"code": code, "scope": scope})


def test_options_list_this_years_quarters_and_three_years(client):
    login(client, "hr.demo")
    d = client.get("/api/hr/cycle-options").json()
    assert [o["code"] for o in d["quarterly"]] == ["Q1-2026", "Q2-2026", "Q3-2026", "Q4-2026"]
    assert [o["code"] for o in d["yearly"]] == ["FY-2026", "FY-2025", "FY-2024"]
    assert [o["is_open"] for o in d["quarterly"]] == [False, False, False, True]
    assert d["current"]["code"] == "Q4-2026" and d["current"]["source"] == "default"


def test_only_hr_can_see_or_change_the_cycle(client):
    login(client, "manager.demo")
    assert client.get("/api/hr/cycle-options").status_code == 403
    assert _apply(client, "Q3-2026", "all").status_code == 403
    login(client, "executive.demo")
    assert _apply(client, "Q3-2026", "self").status_code == 403


def test_unknown_or_unlisted_cycle_is_refused(client):
    login(client, "hr.demo")
    assert _apply(client, "Q9-2026", "self").status_code == 422
    assert _apply(client, "Q4-2026", "everyone").status_code == 422


def test_apply_to_self_changes_only_the_hr_view(client):
    login(client, "hr.demo")
    r = _apply(client, "Q3-2026", "self")
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "self"
    dash = client.get("/api/hr/cycle-dashboard").json()
    assert dash["cycle"] == "Q3-2026" and not dash["is_open"]
    assert dash["totals"]["submitted"] == 0  # past cycles hold no appraisals yet, not Q4's 40
    login(client, "employee.demo")
    me = client.get("/api/cycles/current").json()
    assert me["code"] == "Q4-2026" and me["source"] == "default"


def test_apply_to_all_switches_every_login_and_clears_own_choices(client):
    login(client, "hr.demo")
    _apply(client, "Q2-2026", "self")
    r = _apply(client, "FY-2025", "all")
    assert r.status_code == 200, r.text
    assert r.json()["code"] == "FY-2025" and r.json()["source"] == "everyone"  # HR's own Q2 choice was cleared
    for user in ("employee.demo", "manager.demo", "executive.demo"):
        login(client, user)
        c = client.get("/api/cycles/current").json()
        assert (c["code"], c["source"], c["set_by"]) == ("FY-2025", "everyone", "HR Demo")
    login(client, "employee.demo")
    assert client.get("/api/goals").json() == []  # Q4 goals are not shown in FY 2025
    assert client.get("/api/appraisals/mine").json()["appraisal"] is None
    login(client, "executive.demo")
    assert client.get("/api/exec/overview").json()["cycle"] == "FY-2025"


def test_a_past_cycle_is_read_only_until_hr_switches_back(client):
    login(client, "hr.demo")
    _apply(client, "Q3-2026", "all")
    login(client, "employee.demo")
    r = client.post("/api/goals", json=NEW_GOAL)
    assert r.status_code == 409 and "closed" in r.json()["detail"]
    assert client.post("/api/appraisals/draft").status_code == 409
    coach = client.get("/api/coach").json()
    assert coach["status"]["closed"] and coach["reminders"] == [] and coach["tips"] == []
    login(client, "hr.demo")
    assert _apply(client, "Q4-2026", "all").json()["source"] == "default"  # the open quarter: back to normal, no banner
    make_room(client, by=30)
    login(client, "employee.demo")
    assert client.post("/api/goals", json=NEW_GOAL).status_code == 200


def test_hr_own_choice_wins_until_the_next_apply_to_all(client):
    login(client, "hr.demo")
    _apply(client, "FY-2026", "all")
    assert _apply(client, "Q1-2026", "self").json()["code"] == "Q1-2026"
    login(client, "grace.demo")  # another HR person follows the choice for everyone
    assert client.get("/api/cycles/current").json()["code"] == "FY-2026"
    login(client, "hr.demo")
    back = _apply(client, "FY-2026", "self").json()  # same as everyone: the own choice is simply removed
    assert back["code"] == "FY-2026" and back["source"] == "everyone"


def test_cycle_changes_are_audit_logged(client):
    login(client, "hr.demo")
    _apply(client, "Q3-2026", "self")
    _apply(client, "FY-2024", "all")
    texts = {a["action"]: a["text"] for a in client.get("/api/users/me/activity").json()}
    assert texts["cycle.apply_self"] == "Switched my own view to Q3 2026"
    assert texts["cycle.apply_all"] == "Switched everyone to FY 2024 (was Q4 2026)"
