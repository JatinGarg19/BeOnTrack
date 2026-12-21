"""Only the employee deletes a goal (an agreed goal needs the manager's approval); the manager rejects proposed goals instead."""
from .conftest import login


def _active_goal(client):
    return next(g for g in client.get("/api/goals").json() if g["status"] == "active")


def _gone(client, gid):
    return gid not in [g["id"] for g in client.get("/api/goals").json()]


def test_employee_asks_and_the_manager_approves(client):
    login(client, "employee.demo")
    g = _active_goal(client)
    url = f"/api/goals/{g['id']}"
    assert client.post(f"{url}/delete-request", json={"reason": "ab"}).status_code == 422          # a real reason is required
    asked = client.post(f"{url}/delete-request", json={"reason": "This goal was merged into another one"})
    assert asked.status_code == 200 and asked.json()["delete_request"]["by"] == "employee"
    assert client.post(f"{url}/delete-request", json={"reason": "Asking twice"}).status_code == 409
    assert not _gone(client, g["id"])                                                                # nothing is deleted yet
    assert client.post(f"{url}/delete-decision", json={"approve": True}).status_code == 403          # the employee cannot answer their own request

    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert emp["delete_requests"] == 1
    mine = next(x for x in client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"] if x["id"] == g["id"])
    assert mine["delete_request"]["by"] == "employee" and mine["delete_request"]["reason"]
    assert client.post(f"{url}/delete-decision", json={"approve": False}).status_code == 422         # declining needs a comment
    declined = client.post(f"{url}/delete-decision", json={"approve": False, "comment": "Still needed this quarter"})
    assert declined.status_code == 200 and declined.json()["delete_request"] is None

    login(client, "employee.demo")
    back = next(x for x in client.get("/api/goals").json() if x["id"] == g["id"])
    assert back["delete_declined"] == "Still needed this quarter"
    assert client.post(f"{url}/delete-request", json={"reason": "Asking again after a talk"}).status_code == 200

    login(client, "manager.demo")
    done = client.post(f"{url}/delete-decision", json={"approve": True})
    assert done.status_code == 200 and done.json() == {"deleted": g["id"]}
    login(client, "employee.demo")
    assert _gone(client, g["id"])                                                                    # the goal and its evidence are gone


def test_only_the_owner_and_their_manager_can_ask(client):
    login(client, "employee.demo")
    g = _active_goal(client)
    login(client, "priya.demo")                                                                      # a colleague
    assert client.post(f"/api/goals/{g['id']}/delete-request", json={"reason": "Not my goal at all"}).status_code in (403, 404)
    assert client.post(f"/api/goals/{g['id']}/delete-decision", json={"approve": True}).status_code in (403, 404, 409)


def test_a_manager_cannot_delete_a_goal(client):
    login(client, "employee.demo")
    g = _active_goal(client)
    login(client, "manager.demo")
    r = client.post(f"/api/goals/{g['id']}/delete-request", json={"reason": "I would like it gone"})
    assert r.status_code == 403 and "Only the employee" in r.json()["detail"]
    assert client.post(f"/api/goals/{g['id']}/reject", json={"reason": "No longer needed"}).status_code == 409   # an agreed goal is not rejected either


def test_manager_rejects_a_proposed_goal_and_only_the_employee_deletes_it(client):
    from .conftest import make_room
    make_room(client, by=30)
    login(client, "employee.demo")
    gid = client.post("/api/goals", json={"title": "Rebuild the whole connector layer", "category": "Organization Goals", "weight": 10}).json()["id"]
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    waiting = emp["goals_to_agree"]
    assert client.post(f"/api/goals/{gid}/reject", json={"reason": "no"}).status_code == 422                 # a real reason is needed
    rej = client.post(f"/api/goals/{gid}/reject", json={"reason": "Too big for one quarter"})
    assert rej.status_code == 200 and rej.json()["status"] == "rejected" and rej.json()["manager_reason"] == "Too big for one quarter"
    assert client.post(f"/api/goals/{gid}/reject", json={"reason": "Again"}).status_code == 409
    assert client.post(f"/api/goals/{gid}/agree").status_code == 409                                         # a rejected goal cannot be agreed
    assert client.put(f"/api/goals/{gid}/weightage", json={"weight": 5, "reason": "Smaller"}).status_code == 409
    after = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert after["goals_to_agree"] == waiting - 1                                                           # no longer waiting for the manager
    assert client.delete(f"/api/goals/{gid}").status_code in (403, 404)                                     # the manager cannot delete it

    login(client, "employee.demo")
    mine = next(g for g in client.get("/api/goals").json() if g["id"] == gid)
    assert mine["status"] == "rejected" and mine["manager_reason"]
    assert any("rejected" in r["text"] for r in client.get("/api/coach").json()["reminders"])
    assert client.post("/api/goals", json={"title": "Another goal to use the room", "category": "Organization Goals", "weight": 10}).status_code == 200  # rejected weight is free again
    assert client.delete(f"/api/goals/{gid}").json() == {"removed": gid}                                    # only the employee deletes it
    assert gid not in [g["id"] for g in client.get("/api/goals").json()]


def test_a_goal_in_a_submitted_appraisal_cannot_be_deleted(client):
    from app.db import session
    from app.models import AppraisalClaim, Goal, User
    with session() as db:
        claim = db.query(AppraisalClaim).first()
        gid = claim.goal_id
        name = db.get(User, db.get(Goal, claim.goal_id).owner_id).username
    login(client, name)
    assert client.post(f"/api/goals/{gid}/delete-request", json={"reason": "Cleaning up old goals"}).status_code == 200
    login(client, "manager.demo")
    r = client.post(f"/api/goals/{gid}/delete-decision", json={"approve": True})
    assert r.status_code == 409 and "submitted self-appraisal" in r.json()["detail"]
