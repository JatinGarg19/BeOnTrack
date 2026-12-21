"""Manager approval of linked Jira issues: approve or ask for changes, and what the employee sees."""
from .conftest import login, make_room


def _link(client, key="CONN-129"):
    gid = next(g["id"] for g in client.get("/api/goals").json() if g["status"] in ("active", "at_risk"))
    r = client.post(f"/api/goals/{gid}/jira-links", json={"issue_key": key, "contribution_role": "implementer"})
    assert r.status_code == 200, r.text
    return r.json()["link_id"]


def _mine(client, key):
    return next(i for i in client.post("/api/jira/issues/search", json={}).json()["issues"] if i["key"] == key)


def test_new_links_start_pending_and_the_manager_sees_them(client):
    login(client, "employee.demo")
    lid = _link(client)
    assert _mine(client, "CONN-129")["approval_status"] == "pending"
    login(client, "manager.demo")
    data = client.get("/api/manager/jira-links").json()
    me = next(p for p in data["people"] if p["name"] == "Employee Demo")
    assert any(l["link_id"] == lid and l["approval_status"] == "pending" for l in me["links"])
    assert data["pending"] >= 1 and all(l["score"] is not None and l["hours"] >= 0.5 for l in me["links"])


def test_approving_reaches_the_employee(client):
    login(client, "employee.demo")
    lid = _link(client)
    login(client, "manager.demo")
    r = client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "approved"})
    assert r.status_code == 200, r.text
    assert r.json()["approval_status"] == "approved" and r.json()["score"] is not None and "weightage" not in r.json()
    login(client, "employee.demo")
    mine = _mine(client, "CONN-129")
    assert mine["approval_status"] == "approved"
    goal = next(g for g in client.get("/api/goals").json() if g["id"] == mine["linked_goal_id"])
    assert goal["linked_jira_approved"] >= 1


def test_request_changes_needs_a_comment_and_shows_on_the_employee_side(client):
    login(client, "employee.demo")
    lid = _link(client)
    login(client, "manager.demo")
    assert client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "changes_requested"}).status_code == 422
    ok = client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "changes_requested", "comment": "Link this to the reliability goal."})
    assert ok.status_code == 200
    login(client, "employee.demo")
    mine = _mine(client, "CONN-129")
    assert mine["approval_status"] == "changes_requested" and mine["manager_comment"] == "Link this to the reliability goal."
    reminders = client.get("/api/coach").json()["reminders"]
    assert any("asked for changes" in r["text"] for r in reminders)


def test_employee_edit_sends_it_back_to_pending(client):
    login(client, "employee.demo")
    lid = _link(client)
    login(client, "manager.demo")
    client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "approved"})
    login(client, "employee.demo")
    same = client.patch(f"/api/goal-jira-links/{lid}", json={"contribution_role": "implementer", "contribution_note": "note only"})
    assert same.status_code == 200 and _mine(client, "CONN-129")["approval_status"] == "approved"  # a note-only edit keeps the approval
    client.patch(f"/api/goal-jira-links/{lid}", json={"contribution_role": "owner"})
    assert _mine(client, "CONN-129")["approval_status"] == "pending"


def test_only_the_direct_manager_can_review(client):
    login(client, "employee.demo")
    lid = _link(client)
    login(client, "priya.demo")  # a colleague
    assert client.get("/api/manager/jira-links").status_code == 403
    assert client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "approved"}).status_code in (403, 404)
    login(client, "manager.demo")
    assert client.post(f"/api/manager/jira-links/{lid}/review", json={"decision": "maybe"}).status_code == 422


def test_review_reminder_points_at_the_submitted_appraisal(client):
    login(client, "manager.demo")
    box = client.get("/api/reminders").json()
    rem = next(r for r in box["received"] if r["topic"] == "review_appraisal")
    assert "Priya Demo" in [a["name"] for a in rem["appraisals"]]  # every report whose appraisal is waiting gets a button
    # the id it carries is the one Team reviews opens
    reviewees = client.get("/api/manager/reviewees").json()
    assert all(a["appraisal_id"] in [r["appraisal_id"] for r in reviewees] for a in rem["appraisals"])
    assert all(r["appraisals"] == [] for r in box["received"] if r["topic"] != "review_appraisal")
    login(client, "hr.demo")  # the sender sees no button on their own sent copy
    assert all(r["appraisals"] == [] for r in client.get("/api/reminders").json()["sent"])


def test_manager_sees_who_proposed_goals(client):
    make_room(client, by=30)
    login(client, "employee.demo")
    client.post("/api/goals", json={"title": "Reduce flaky tests in the connector suite", "category": "Company Goals", "weight": 5})
    login(client, "manager.demo")
    rows = client.get("/api/manager/reviewees").json()
    emp = next(r for r in rows if r["name"] == "Employee Demo")
    assert emp["goals_to_agree"] >= 1
    assert rows[0]["goals_to_agree"] + (rows[0]["stage"] == "submitted") >= rows[-1]["goals_to_agree"] + (rows[-1]["stage"] == "submitted")  # busiest first
    gid = next(g["id"] for g in client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"] if g["status"] in ("draft", "pending_approval"))
    assert client.post(f"/api/goals/{gid}/agree").status_code == 200
    again = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert again["goals_to_agree"] == emp["goals_to_agree"] - 1  # agreeing clears it from the count


def test_manager_modifies_a_goal_weightage_with_a_reason(client):
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    goal = client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"][0]
    url = f"/api/goals/{goal['id']}/weightage"
    assert client.put(url, json={"weight": goal["weight"] - 5}).status_code == 422                       # a reason is required
    assert client.put(url, json={"weight": goal["weight"] - 5, "reason": "ab"}).status_code == 422       # and a real one
    assert client.put(url, json={"weight": goal["weight"], "reason": "No change at all"}).status_code == 409
    assert client.put(url, json={"weight": 101, "reason": "Too much"}).status_code == 422
    ok = client.put(url, json={"weight": goal["weight"] - 5, "reason": "More customer escalations this quarter"})
    assert ok.status_code == 200 and ok.json()["weight"] == goal["weight"] - 5
    login(client, "employee.demo")
    assert next(g for g in client.get("/api/goals").json() if g["id"] == goal["id"])["weight"] == goal["weight"] - 5  # shows on My goals
    assert client.put(url, json={"weight": 1, "reason": "I would rather have less"}).status_code == 403  # only the manager can


def test_modify_on_a_proposed_goal_sends_it_back_and_the_employee_resubmits(client):
    make_room(client, by=30)
    login(client, "employee.demo")
    gid = client.post("/api/goals", json={"title": "Document the retry rules for support", "category": "Company Goals", "weight": 10}).json()["id"]
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    before = emp["goals_to_agree"]
    assert client.put(f"/api/goals/{gid}/weightage", json={"weight": 5}).status_code == 422                 # a reason is required
    sent = client.put(f"/api/goals/{gid}/weightage", json={"weight": 5, "reason": "Smaller than the reliability goals"})
    assert sent.status_code == 200 and sent.json()["awaiting"] == "employee" and sent.json()["weight"] == 10  # not changed yet
    assert sent.json()["recommended_weight"] == 5 and sent.json()["manager_reason"]
    assert client.post(f"/api/goals/{gid}/agree").status_code == 409                                        # Agree is off while it is with the employee
    after = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert after["goals_to_agree"] == before - 1 and after["goals_with_employee"] == 1
    assert client.post(f"/api/goals/{gid}/resubmit", json={}).status_code in (403, 404)                     # only the owner resubmits

    login(client, "employee.demo")
    mine = next(g for g in client.get("/api/goals").json() if g["id"] == gid)
    assert mine["awaiting"] == "employee" and mine["recommended_weight"] == 5
    assert any("sent back" in r["text"] for r in client.get("/api/coach").json()["reminders"])
    back = client.post(f"/api/goals/{gid}/resubmit", json={})                                                # accept the recommendation
    assert back.status_code == 200 and back.json()["weight"] == 5 and back.json()["awaiting"] == "manager"
    assert client.post(f"/api/goals/{gid}/resubmit", json={}).status_code == 409                             # nothing left to resubmit

    login(client, "manager.demo")
    assert next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")["goals_to_agree"] == before
    assert client.post(f"/api/goals/{gid}/agree").status_code == 200                                         # and now it can be agreed


def test_modify_on_an_agreed_goal_still_changes_it_directly(client):
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    goal = next(g for g in client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"] if g["status"] == "active")
    r = client.put(f"/api/goals/{goal['id']}/weightage", json={"weight": goal["weight"] - 1, "reason": "Rebalancing the quarter"})
    assert r.status_code == 200 and r.json()["weight"] == goal["weight"] - 1 and r.json()["awaiting"] == "manager"


def test_employee_sees_the_managers_change_until_they_acknowledge_it(client):
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    goal = next(g for g in client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"] if g["status"] == "active")
    new = goal["weight"] - 2
    assert client.put(f"/api/goals/{goal['id']}/weightage", json={"weight": new, "reason": "More escalations this quarter"}).status_code == 200
    login(client, "employee.demo")
    mine = next(g for g in client.get("/api/goals").json() if g["id"] == goal["id"])
    assert mine["manager_change"] == {"from": goal["weight"], "to": new, "reason": "More escalations this quarter", "at": mine["manager_change"]["at"]}
    assert any("changed the weightage" in r["text"] for r in client.get("/api/coach").json()["reminders"])
    assert client.post(f"/api/goals/{goal['id']}/change-seen").status_code == 200
    gone = next(g for g in client.get("/api/goals").json() if g["id"] == goal["id"])
    assert gone["manager_change"] is None and gone["weight"] == new
    assert not any("changed the weightage" in r["text"] for r in client.get("/api/coach").json()["reminders"])
    login(client, "manager.demo")  # only the owner can acknowledge
    assert client.post(f"/api/goals/{goal['id']}/change-seen").status_code in (403, 404)


def test_total_goal_weightage_is_capped_at_80_for_everyone(client):
    login(client, "employee.demo")
    msg = lambda r: r.json()["detail"]
    new = {"title": "Improve the release checklist", "category": "Company Goals", "weight": 5}
    r = client.post("/api/goals", json=new)                                   # the seeded person already has 100 in total
    assert r.status_code == 422 and "at most 80" in msg(r) and "already used" in msg(r)
    make_room(client, by=30)                                                  # lowering is always allowed: 70 used, 10 left
    login(client, "employee.demo")
    assert client.post("/api/goals", json={**new, "weight": 11}).status_code == 422   # 70 + 11 > 80
    gid = client.post("/api/goals", json={**new, "weight": 10}).json()["id"]          # 70 + 10 = 80 fits
    login(client, "manager.demo")                                              # the manager cannot push it over either
    over = client.put(f"/api/goals/{gid}/weightage", json={"weight": 11, "reason": "Bigger than planned"})
    assert over.status_code == 422 and "at most 80" in msg(over)
    assert client.put(f"/api/goals/{gid}/weightage", json={"weight": 6, "reason": "Smaller is fine"}).status_code == 200   # a proposed goal: sent back with the recommendation
    login(client, "employee.demo")                                             # the employee's resubmission is checked as well
    assert client.post(f"/api/goals/{gid}/resubmit", json={"weight": 11}).status_code == 422
    assert client.post(f"/api/goals/{gid}/resubmit", json={"weight": 6}).status_code == 200
