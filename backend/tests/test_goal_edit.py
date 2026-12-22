"""An employee edits a goal freely until the manager has agreed it; after that the change needs the manager's approval."""
from .conftest import login, make_room


def _active(client):
    return next(g for g in client.get("/api/goals").json() if g["status"] == "active")


def test_a_goal_nobody_has_agreed_is_edited_at_once(client):
    make_room(client, by=30)
    login(client, "employee.demo")
    gid = client.post("/api/goals", json={"title": "Write the on-call handbook", "category": "Organization Goals", "weight": 5}).json()["id"]
    r = client.put(f"/api/goals/{gid}", json={"title": "Write and review the on-call handbook", "weight": 8, "success_criteria": "Support signs it off"})
    assert r.status_code == 200 and r.json()["needs_approval"] is False
    assert (r.json()["title"], r.json()["weight"], r.json()["success_criteria"]) == ("Write and review the on-call handbook", 8, "Support signs it off")
    assert client.put(f"/api/goals/{gid}", json={"weight": 8}).status_code == 409                       # nothing changed
    assert client.put(f"/api/goals/{gid}", json={"weight": 50}).status_code == 422                      # still under the 80 limit
    login(client, "manager.demo")
    assert client.put(f"/api/goals/{gid}", json={"weight": 3}).status_code == 403                       # only the employee edits


def test_an_agreed_goal_changes_only_after_the_manager_approves(client):
    login(client, "employee.demo")
    g = _active(client)
    url = f"/api/goals/{g['id']}"
    assert client.put(url, json={"weight": g["weight"] - 5}).status_code == 422                          # a reason is required
    sent = client.put(url, json={"weight": g["weight"] - 5, "title": "A clearer name for this goal", "reason": "The scope got smaller"})
    assert sent.status_code == 200 and sent.json()["needs_approval"] is True
    assert sent.json()["weight"] == g["weight"] and sent.json()["title"] == g["title"]                  # unchanged until approved
    assert sent.json()["change_request"]["weight"] == g["weight"] - 5
    assert client.put(url, json={"weight": g["weight"] - 6, "reason": "Again"}).status_code == 409        # one request at a time

    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert emp["change_requests"] == 1
    row = next(x for x in client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"] if x["id"] == g["id"])
    assert row["change_request"]["reason"] == "The scope got smaller"
    assert client.post(f"{url}/change-decision", json={"approve": False}).status_code == 422             # declining needs a comment
    declined = client.post(f"{url}/change-decision", json={"approve": False, "comment": "Keep the original scope this quarter"})
    assert declined.status_code == 200 and declined.json()["change_request"] is None and declined.json()["weight"] == g["weight"]

    login(client, "employee.demo")
    back = _active(client)
    assert back["change_declined"] == "Keep the original scope this quarter" and back["weight"] == g["weight"]
    assert client.put(url, json={"weight": g["weight"] - 5, "reason": "Trying again after a talk"}).status_code == 200
    assert client.post(f"{url}/change-withdraw").status_code == 200                                      # the employee can withdraw
    assert client.post(f"{url}/change-withdraw").status_code == 409
    assert client.put(url, json={"weight": g["weight"] - 5, "title": "A clearer name for this goal", "reason": "Third time"}).status_code == 200

    login(client, "employee.demo")
    assert client.post(f"{url}/change-decision", json={"approve": True}).status_code == 403              # not the employee's call
    login(client, "manager.demo")
    ok = client.post(f"{url}/change-decision", json={"approve": True})
    assert ok.status_code == 200 and ok.json()["weight"] == g["weight"] - 5 and ok.json()["title"] == "A clearer name for this goal"
    assert ok.json()["change_request"] is None
    assert next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")["change_requests"] == 0


def test_a_change_that_would_break_the_80_limit_is_refused_up_front(client):
    make_room(client, by=30)                                                                             # 70 used, 10 left
    login(client, "employee.demo")
    g = _active(client)
    over = client.put(f"/api/goals/{g['id']}", json={"weight": g["weight"] + 11, "reason": "Needs far more time"})
    assert over.status_code == 422 and "at most 80" in over.json()["detail"]
