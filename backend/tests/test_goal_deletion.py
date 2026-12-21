"""Deleting a goal needs the other side's approval: the employee asks the manager, or the manager asks the employee."""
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


def test_manager_asks_and_the_employee_decides(client):
    login(client, "employee.demo")
    g = _active_goal(client)
    url = f"/api/goals/{g['id']}"
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert client.post(f"{url}/delete-request", json={"reason": "Not part of the plan any more"}).status_code == 200
    assert client.post(f"{url}/delete-decision", json={"approve": True}).status_code == 403          # the manager cannot answer their own request
    assert next(r for r in client.get("/api/manager/reviewees").json() if r["user_id"] == emp["user_id"])["delete_requests"] == 0  # it waits on the employee

    login(client, "employee.demo")
    mine = next(x for x in client.get("/api/goals").json() if x["id"] == g["id"])
    assert mine["delete_request"]["by"] == "manager" and mine["delete_request"]["reason"]
    assert client.post(f"{url}/delete-decision", json={"approve": False}).status_code == 422
    assert client.post(f"{url}/delete-decision", json={"approve": False, "comment": "I am still working on it"}).status_code == 200

    login(client, "manager.demo")
    assert client.post(f"{url}/delete-request", json={"reason": "Second try, it is not in scope"}).status_code == 200
    assert client.post(f"{url}/delete-withdraw").status_code == 200                                  # the asker can withdraw
    assert client.post(f"{url}/delete-withdraw").status_code == 409
    assert client.post(f"{url}/delete-request", json={"reason": "Third try, final"}).status_code == 200
    login(client, "employee.demo")
    assert client.post(f"{url}/delete-decision", json={"approve": True}).json() == {"deleted": g["id"]}
    assert _gone(client, g["id"])


def test_only_the_owner_and_their_manager_can_ask(client):
    login(client, "employee.demo")
    g = _active_goal(client)
    login(client, "priya.demo")                                                                      # a colleague
    assert client.post(f"/api/goals/{g['id']}/delete-request", json={"reason": "Not my goal at all"}).status_code in (403, 404)
    assert client.post(f"/api/goals/{g['id']}/delete-decision", json={"approve": True}).status_code in (403, 404, 409)


def test_a_goal_in_a_submitted_appraisal_cannot_be_deleted(client):
    from app.db import session
    from app.models import AppraisalClaim, Goal
    with session() as db:
        claim = db.query(AppraisalClaim).first()
        owner = db.get(Goal, claim.goal_id).owner_id
        gid = claim.goal_id
        from app.models import User
        name = db.get(User, owner).username
    login(client, "manager.demo")
    assert client.post(f"/api/goals/{gid}/delete-request", json={"reason": "Cleaning up old goals"}).status_code == 200
    login(client, name)
    r = client.post(f"/api/goals/{gid}/delete-decision", json={"approve": True})
    assert r.status_code == 409 and "submitted self-appraisal" in r.json()["detail"]
