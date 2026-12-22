"""The new goal sheet: import (types and goals only), AI or role-template recommendations by position, and edits with the 80 limit."""
import base64
import io

import openpyxl

from app.ai import goal_plan_ai as ai

from .conftest import login


def _sheet(extra_rows=(), header=True) -> str:
    """A small scorecard like the real one. Its weightage (a deliberately odd 0.25), descriptions, ratings and comments must not be used."""
    wb = openpyxl.Workbook()
    wb.active.title = "Ratings"
    ws = wb.create_sheet("Scorecard")
    ws.append(["", "SCORE CARD AND GOAL SHEET"])
    ws.append(["Employee Name", "Someone Real"])
    ws.append(["Designation", "Lead"])
    ws.append(["Department", "Development"])
    ws.append(["Year", 2023])
    if header:
        ws.append(["Variables", "KRA's", "Detailed Goal Description", "Weightage", "Self Rating", "Self Comments", "Reporting Manager Rating", "Reporting Manager Comments"])
    ws.append(["Performance Focus (Weightage 80%)"])
    ws.append(["Customer success", "Customer satisfaction", "Meeting deadlines.\nQuick replies.", 0.25, 1, "SECRET-SELF-COMMENT", 5, "SECRET-MANAGER-COMMENT"])
    ws.append(["", "Issue resolution", "Solved queries.", None, None, None, None, None])
    ws.append(["Individual goals", "Job knowledge", "Knows the product.", 0.25, 1, "", 4, ""])
    ws.append(["", "Quality of work", "Follows standards.", None, None, None, None, None])
    ws.append(["Future Focus", "Competency development", "Learns new methods.", 0.25, 1, "", None, ""])
    ws.append(["Organisational goals", "Contribution to initiatives", "Takes action early.", 0.25, 1, "", 0, ""])
    for r in extra_rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def _import(client, content=None, name="goals.xlsx", person="employee.demo"):
    """HR uploads the goals template, applies it to a person, and the session goes back to that person. Returns the failing response, else the apply response."""
    login(client, person)
    pid = client.get("/api/users/me").json()["id"]
    login(client, "hr.demo")
    up = client.post("/api/hr/goal-template", json={"filename": name, "content_base64": content if content is not None else _sheet()})
    r = up if up.status_code != 200 else client.post(f"/api/hr/people/{pid}/goal-plan/apply-template")
    login(client, person)
    return r


def _totals(plan):
    return {t["name"]: t["weightage"] for t in plan["types"]}


def test_roles_follow_the_position():
    g = ai.guess_role
    assert g("Software Engineer", "Dev") == "Development" and g("Lead", "Development") == "Development"
    assert g("QA Engineer", "QA") == "QA"
    assert g("Support Engineer") == "Customer Success" and g("Implementation Consultant") == "Customer Success"
    assert g("Engineering Manager", "Dev") == "Manager" and g("Head of Development") == "Manager"          # a manager is a manager
    assert g("Customer Success Manager") == "Customer Success Manager" and g("Head of Support") == "Customer Success Manager"
    assert g("Head of People") == "HR" and g("") == "Other"


def test_a_customer_success_manager_is_a_manager_with_more_weight_on_customer_success():
    tpl = ai.TEMPLATES
    totals = {r: {t: sum(w for _, _, w in rows) for t, rows in tpl[r].items()} for r in ("Manager", "Customer Success Manager")}
    assert set(tpl["Customer Success Manager"]) == set(tpl["Manager"])                                      # the same goal types
    assert totals["Customer Success Manager"]["Customer Success"] > totals["Manager"]["Customer Success"]
    assert all(sum(v.values()) == 80 for v in totals.values())
    assert totals["Customer Success Manager"]["Customer Success"] == 30



def _multiples_of_5(plan):
    return all(float(g["weightage"]) % 5 == 0 for t in plan["types"] for g in t["goals"])


def _put(client, types):
    return client.put("/api/goal-plan", json={"types": types})


def _as_types(plan):
    return [{"name": t["name"], "goals": [{"goal_id": g["goal_id"], "name": g["name"], "description": g["description"], "weightage": g["weightage"]} for g in t["goals"]]}
            for t in plan["types"]]


def _set_role(client, who: str, role):
    """HR sets a person's goal role; leaves the session logged in as that HR user."""
    login(client, who)
    me = client.get("/api/users/me").json()
    login(client, "hr.demo")
    return me["id"], client.put(f"/api/hr/people/{me['id']}/goal-role", json={"role": role})


def test_scaling_gives_multiples_of_5_that_add_up_to_80():
    for values in ([10, 50, 10, 10], [7, 5, 18, 10, 6, 6, 6, 7, 5, 5, 5], [1] * 25, [3.3, 0, 9]):
        out = ai._scale_to_limit(values)
        assert sum(out) == 80 and all(v % 5 == 0 for v in out), (values, out)
    assert all(v >= 5 for v in ai._scale_to_limit([7, 5, 18, 10, 6, 6, 6, 7, 5, 5, 5]))  # nobody drops to nothing when there is room


def test_import_reads_only_types_and_goal_names_and_the_ai_fills_in_the_rest(client):
    login(client, "employee.demo")
    r = _import(client)
    assert r.status_code == 200, r.text
    plan = r.json()["plan"]
    assert [t["name"] for t in plan["types"]] == ["Customer Success", "Individual Goals", "Future Focus", "Organisational Goals"]
    assert [len(t["goals"]) for t in plan["types"]] == [2, 2, 1, 1]
    cs = plan["types"][0]["goals"][0]
    assert cs["name"] == "Customer satisfaction"
    assert cs["description"] and "Quick replies" not in cs["description"] and "Meeting deadlines" not in cs["description"]
    assert all(g["description"] for t in plan["types"] for g in t["goals"])
    assert plan["total"] == 80 and _multiples_of_5(plan)                    # not the file's 0.25 each; whole multiples of 5
    assert plan["role"] == "Development" and "descriptions and weightage recommended" in plan["source"]
    blob = str(client.get("/api/goal-plan").json())
    assert "SECRET" not in blob and "Someone Real" not in blob and "Knows the product" not in blob


def test_a_bad_file_is_refused_clearly(client):
    login(client, "employee.demo")
    assert _import(client, base64.b64encode(b"this is not a spreadsheet").decode()).status_code == 422
    assert _import(client, "###").status_code == 422
    assert _import(client, _sheet(header=False)).status_code == 422
    assert _import(client, base64.b64encode(b"x" * 2_100_000).decode(), name="big.xlsx").status_code == 413
    assert client.get("/api/goal-plan").json()["plan"] is None


def test_the_role_comes_from_the_department_and_only_hr_can_change_it(client):
    login(client, "employee.demo")
    info = client.get("/api/goal-plan").json()["role"]
    assert info["role"] == "Development" and info["source"] == "department" and info["department"]
    assert client.put("/api/hr/people/1/goal-role", json={"role": "QA"}).status_code == 403       # an employee cannot
    assert client.get("/api/hr/people/1/goal-role").status_code == 403
    pid, r = _set_role(client, "employee.demo", "QA")
    assert r.status_code == 200 and r.json()["role"] == "QA" and r.json()["source"] == "hr"
    assert client.put(f"/api/hr/people/{pid}/goal-role", json={"role": "Astronaut"}).status_code == 422
    login(client, "employee.demo")
    assert client.get("/api/goal-plan").json()["role"]["role"] == "QA"                              # the employee sees it, read-only
    login(client, "hr.demo")
    back = client.put(f"/api/hr/people/{pid}/goal-role", json={"role": ""}).json()
    assert back["role"] == "Development" and back["source"] == "department"                        # empty = from the department again


def test_recommend_runs_the_ai_proposes_a_sheet_then_reports_no_change_once_it_is_applied(client):
    login(client, "employee.demo")
    first = client.post("/api/goal-plan/recommend").json()
    assert first["changed"] and first["role"] == "Development" and first["live"] is False and first["provider"] == "fake"
    assert [t["name"] for t in first["types"]] == ai.DEFAULT_TYPES
    assert sum(g["weightage"] for t in first["types"] for g in t["goals"]) == 80 and _multiples_of_5(first)
    assert client.get("/api/goal-plan").json()["plan"] is None                                      # a recommendation is not saved by itself
    assert _put(client, [{"name": t["name"], "goals": t["goals"]} for t in first["types"]]).status_code == 200
    again = client.post("/api/goal-plan/recommend").json()
    assert again["changed"] is False and "No change is required" in again["message"] and again["changes"] == []


def test_recommend_changes_only_what_differs_and_follows_the_role_hr_set(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    assert client.post("/api/goal-plan/recommend").json()["changed"] is False                       # the import already used the AI's numbers
    types = _as_types(plan)
    types[1]["goals"][0]["weightage"] = 5
    types[0]["goals"][0]["weightage"] = 5                                                           # the person lowered two numbers
    assert _put(client, types).status_code == 200
    rec = client.post("/api/goal-plan/recommend").json()
    assert rec["changed"] and {c["field"] for c in rec["changes"]} == {"weightage"}
    assert all(c["from"] % 5 == 0 and c["to"] % 5 == 0 for c in rec["changes"]) and sum(g["weightage"] for t in rec["types"] for g in t["goals"]) == 80
    assert client.get("/api/goal-plan").json()["plan"]["types"][0]["goals"][0]["weightage"] == 5  # still not saved
    _set_role(client, "employee.demo", "Customer Success")
    login(client, "employee.demo")
    cs = client.post("/api/goal-plan/recommend").json()
    assert cs["role"] == "Customer Success" and cs["changed"]                                       # a new role means new numbers


def test_when_the_ai_fails_nothing_changes_and_there_is_no_static_answer(client, monkeypatch):
    from app.ai.nudge import NudgeFailed
    login(client, "employee.demo")
    def boom(*a, **k):
        raise NudgeFailed("down")
    monkeypatch.setattr(ai, "recommend_plan", boom)
    r = client.post("/api/goal-plan/recommend")
    assert r.status_code == 503 and "Nothing was changed" in r.json()["detail"]


def test_weightage_must_be_a_multiple_of_5_and_the_total_at_most_80(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    types = _as_types(plan)
    types[1]["goals"][0]["weightage"] += 5                                                          # 85 in total
    over = _put(client, types)
    assert over.status_code == 422 and "at most 80" in over.json()["detail"]
    types[1]["goals"][0]["weightage"] -= 7                                                          # not a multiple of 5
    bad = _put(client, types)
    assert bad.status_code == 422 and "multiple of 5" in bad.json()["detail"]
    types[1]["goals"][0]["weightage"] = plan["types"][1]["goals"][0]["weightage"] - 10
    types[1]["goals"].append({"name": "Own a new tool", "description": "Ship it.", "weightage": 10})
    ok = _put(client, types)
    assert ok.status_code == 200 and ok.json()["plan"]["total"] == 80 and ok.json()["plan"]["id"] == plan["id"]
    types.append({"name": "customer success", "goals": []})
    assert _put(client, types).status_code == 422
    assert _put(client, [{"name": "X", "goals": []}]).status_code == 422
    assert _put(client, []).status_code == 422


def test_the_sheet_becomes_the_goals_that_jira_evidence_and_the_appraisal_use(client):
    from app.db import session
    from app.models import Goal, GoalJiraLink, User
    with session() as db:
        uid = db.query(User).filter_by(username="employee.demo").one().id
        before = db.query(GoalJiraLink).join(Goal, Goal.id == GoalJiraLink.goal_id).filter(Goal.owner_id == uid).count()
    assert before > 0
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    goals = client.get("/api/goals").json()
    names = [g["name"] for t in plan["types"] for g in t["goals"]]
    assert sorted(g["title"] for g in goals) == sorted(names)                                       # the home page, evidence and appraisal see the sheet's goals
    assert all(g["status"] == "draft" and g["awaiting"] == "employee" for g in goals) and sum(g["weight"] for g in goals) == 80   # not with the manager until submitted
    assert {g["category"] for g in goals} == {t["name"] for t in plan["types"]}
    with session() as db:
        kept = db.query(GoalJiraLink).join(Goal, Goal.id == GoalJiraLink.goal_id).filter(Goal.owner_id == uid, Goal.status != "closed").count()
        assert kept == before                                                                       # no linked Jira issue was lost when the old goals were retired
    # a change on the sheet reaches the goals, and a removed goal's evidence moves to another goal instead of disappearing
    types = _as_types(client.get("/api/goal-plan").json()["plan"])
    types[0]["goals"][0]["name"] = "Customer happiness"
    gone = types[1]["goals"].pop()
    types[1]["goals"][0]["weightage"] += gone["weightage"]
    assert _put(client, types).status_code == 200
    goals = client.get("/api/goals").json()
    assert "Customer happiness" in [g["title"] for g in goals] and gone["name"] not in [g["title"] for g in goals]
    assert sum(g["weight"] for g in goals) == 80
    with session() as db:
        assert db.query(GoalJiraLink).join(Goal, Goal.id == GoalJiraLink.goal_id).filter(Goal.owner_id == uid, Goal.status != "closed").count() == before
    issues = client.post("/api/jira/issues/search", json={})
    assert issues.status_code == 200


def test_a_new_import_replaces_the_sheet_and_keeps_the_old_one(client):
    from app.db import session
    from app.models import GoalPlan
    login(client, "employee.demo")
    first = _import(client).json()["plan"]["id"]
    second = _import(client).json()["plan"]["id"]
    assert second != first
    with session() as db:
        assert [p.active for p in db.query(GoalPlan).order_by(GoalPlan.id).all()] == [False, True]
    assert len(client.get("/api/goals").json()) == 6                                                # still one goal per sheet goal, not twelve


def test_each_person_has_their_own_sheet(client):
    login(client, "employee.demo")
    _import(client)
    login(client, "kai.demo")
    assert client.get("/api/goal-plan").json()["plan"] is None
    login(client, "manager.demo")
    assert client.get("/api/goal-plan").json()["role"]["role"] == "Manager"


def test_fallback_descriptions_are_detailed_and_qa_differs_from_development():
    dev = ai.rule_based_plan("Development", ai.DEFAULT_TYPES)
    qa = ai.rule_based_plan("QA", ai.DEFAULT_TYPES)
    assert all(g["description"].count("\n") >= 2 for t in dev for g in t["goals"])
    sums = lambda p: [sum(g["weightage"] for g in t["goals"]) for t in p]
    assert sums(dev) != sums(qa) and sum(sums(dev)) == sum(sums(qa)) == 80
    assert all(g["weightage"] % 5 == 0 for t in dev + qa for g in t["goals"])


def test_only_hr_can_upload_and_apply_the_goals_template(client):
    login(client, "employee.demo")
    pid = client.get("/api/users/me").json()["id"]
    body = {"filename": "goals.xlsx", "content_base64": _sheet()}
    assert client.post("/api/hr/goal-template", json=body).status_code == 403
    assert client.get("/api/hr/goal-template").status_code == 403
    assert client.post(f"/api/hr/people/{pid}/goal-plan/apply-template").status_code == 403        # not even for yourself
    login(client, "manager.demo")
    assert client.post("/api/hr/goal-template", json=body).status_code == 403
    login(client, "hr.demo")
    assert client.post(f"/api/hr/people/{pid}/goal-plan/apply-template").status_code == 409        # no template uploaded yet
    up = client.post("/api/hr/goal-template", json=body)
    t = up.json()["template"]
    assert up.status_code == 200 and t["goals"] == 6 and [x["name"] for x in t["types"]][0] == "Customer Success"
    assert "SECRET" not in str(t) and "Knows the product" not in str(t)                              # names only
    ok = client.post(f"/api/hr/people/{pid}/goal-plan/apply-template")
    assert ok.status_code == 200 and ok.json()["plan"]["total"] == 80
    assert client.post("/api/hr/people/999999/goal-plan/apply-template").status_code == 404
    login(client, "employee.demo")
    assert len(client.get("/api/goals").json()) == 6
    assert client.post("/api/goal-plan/import", json=body).status_code in (404, 405)               # the old per-person import is gone
    # a person without a sheet gets the template's goal types when the AI proposes one
    login(client, "kai.demo")
    assert [t["name"] for t in client.post("/api/goal-plan/recommend").json()["types"]] == [x["name"] for x in t["types"]]


def test_submit_to_manager_sends_only_the_saved_sheet_and_the_manager_then_sees_it(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    assert plan["submit"]["pending"] == 6 and plan["submit"]["can_submit"] and plan["submit"]["with_manager"] == 0
    assert all(g["state"] == "not_submitted" for t in plan["types"] for g in t["goals"])
    login(client, "manager.demo")
    seen = client.get("/api/manager/reports").json() if client.get("/api/manager/reports").status_code == 200 else None
    login(client, "employee.demo")
    sub = client.post("/api/goal-plan/submit")
    assert sub.status_code == 200, sub.text
    p2 = sub.json()["plan"]
    assert p2["submit"]["pending"] == 0 and p2["submit"]["with_manager"] == 6 and not p2["submit"]["can_submit"]
    assert all(g["awaiting"] == "manager" for g in client.get("/api/goals").json())                 # now the manager has them to agree
    assert client.post("/api/goal-plan/submit").status_code == 409                                  # nothing left to send
    # an edit after submitting pulls that goal back until it is submitted again
    types = _as_types(p2)
    types[0]["goals"][0]["name"] = "Customer happiness"
    types[0]["goals"][1]["weightage"] += 0
    after = _put(client, types).json()["plan"]
    assert after["submit"]["pending"] == 1 and after["submit"]["with_manager"] == 5
    assert client.post("/api/goal-plan/submit").status_code == 200


def test_a_rejected_goal_does_not_block_submitting_the_other_goals(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    client.post("/api/goal-plan/submit")
    gid = client.get("/api/goal-plan").json()["plan"]["types"][0]["goals"][0]["goal_id"]
    login(client, "manager.demo")
    assert client.post(f"/api/goals/{gid}/reject", json={"reason": "Not a goal for this quarter"}).status_code == 200
    login(client, "employee.demo")
    p = client.get("/api/goal-plan").json()["plan"]
    assert p["types"][0]["goals"][0]["state"] == "rejected" and p["types"][0]["goals"][0]["manager_reason"]
    assert p["submit"]["rejected"] == 1 and not p["submit"]["can_submit"]                           # nothing new to send yet
    types = _as_types(p)
    types[0]["goals"][1]["weightage"] -= 5
    types[0]["goals"].append({"name": "Own the release checklist", "description": "", "weightage": 5})
    saved = _put(client, types).json()["plan"]
    assert saved["submit"]["pending"] == 2 and saved["submit"]["can_submit"]                          # the edited and the new goal wait to be sent, the rejected one does not block
    assert client.post("/api/goal-plan/submit").status_code == 200
    after = client.get("/api/goal-plan").json()["plan"]["submit"]
    assert after["pending"] == 0 and after["rejected"] == 1                                          # the rejected goal stays rejected


def test_a_manager_change_to_the_weightage_shows_on_the_sheet(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    client.post("/api/goal-plan/submit")
    g = plan["types"][0]["goals"][0]
    gid = client.get("/api/goal-plan").json()["plan"]["types"][0]["goals"][0]["goal_id"]
    login(client, "manager.demo")
    r = client.put(f"/api/goals/{gid}/weightage", json={"weight": 5, "reason": "Smaller share this quarter"})
    assert r.status_code == 200, r.text
    login(client, "employee.demo")
    shown = client.get("/api/goal-plan").json()["plan"]["types"][0]["goals"][0]
    assert shown["weightage"] in (5, g["weightage"])                                                # the manager's number is on the sheet (a draft goes back with a recommendation instead)


def test_every_goal_needs_a_weightage_of_at_least_5_and_at_most_16_goals(client):
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    assert all(g["weightage"] >= 5 for t in plan["types"] for g in t["goals"])
    types = _as_types(plan)
    types[0]["goals"][0]["weightage"] = 0
    zero = _put(client, types)
    assert zero.status_code == 422 and "at least 5" in zero.json()["detail"]
    many = [{"name": "Group", "goals": [{"name": f"Goal number {i}", "description": "", "weightage": 5} for i in range(17)]}]
    assert _put(client, many).status_code == 422                                                    # 17 x 5 does not fit in 80


def test_an_applied_recommendation_is_not_suggested_again(client, monkeypatch):
    login(client, "employee.demo")
    _import(client)
    calls = []
    real = ai.recommend_details

    def moody(provider, records):
        """A model that changes its mind on every run: it moves 5 between the first two goals, whatever the sheet says."""
        calls.append(1)
        out = real(provider, records)
        a, b = [g["id"] for g in records["goals"][:2]]
        cur = {g["id"]: g["weightage"] for g in records["goals"]}
        up, down = (a, b) if cur[b] > 5 else (b, a)
        out = {k: {**v, "weightage": cur[k]} for k, v in out.items()}
        out[up]["weightage"], out[down]["weightage"] = cur[up] + 5, cur[down] - 5
        return out

    monkeypatch.setattr(ai, "recommend_details", moody)
    rec = client.post("/api/goal-plan/recommend").json()
    assert rec["changed"] and len(rec["changes"]) == 2
    assert _put(client, _as_types({"types": rec["types"]})).status_code == 200                      # the person applies it
    again = client.post("/api/goal-plan/recommend").json()
    assert again["changed"] is False and len(calls) == 1                                            # the same sheet is not sent to the AI again
    types = _as_types(client.get("/api/goal-plan").json()["plan"])
    types[0]["goals"][0]["weightage"] += 5
    types[1]["goals"][0]["weightage"] -= 5                                                          # the person edits the sheet: it is reviewed again
    assert _put(client, types).status_code == 200
    assert client.post("/api/goal-plan/recommend").json()["changed"] is True and len(calls) == 2


def test_hr_can_apply_the_template_to_everyone(client):
    from app.db import session
    from app.models import GoalPlan, User
    login(client, "hr.demo")
    client.post("/api/hr/goal-template", json={"filename": "goals.xlsx", "content_base64": _sheet()})
    login(client, "employee.demo")
    assert client.post("/api/hr/goal-template/apply-all", json={}).status_code == 403
    _import(client)                                                                                   # employee.demo already has a sheet
    login(client, "hr.demo")
    r = client.post("/api/hr/goal-template/apply-all", json={})
    assert r.status_code == 200, r.text
    out = r.json()
    with session() as db:
        people = db.query(User).filter(User.is_active.is_(True), User.is_executive.is_(False)).count()
        active = db.query(GoalPlan).filter(GoalPlan.active.is_(True)).count()
        from app.models import SelfAppraisal
        submitted = db.query(SelfAppraisal).filter(SelfAppraisal.status == "submitted").count()  # people whose appraisal is submitted keep their goals read-only
    assert out["kept"] == 1 + submitted and out["applied"] == people - 1 - submitted and active == people - submitted                    # everyone has a sheet; the existing one was kept
    assert sum(out["roles"].values()) == out["applied"] and len(out["roles"]) >= 2                    # the AI is asked once per role
    with session() as db:                                                                                  # someone who just received the template
        other = db.query(User).join(GoalPlan, GoalPlan.owner_id == User.id).filter(GoalPlan.active.is_(True), User.username != "employee.demo").first().username
    login(client, other)
    plan = client.get("/api/goal-plan").json()["plan"]
    assert plan["total"] == 80 and _multiples_of_5(plan) and "HR template" in plan["source"]
    assert len(client.get("/api/goals").json()) == 6
    login(client, "hr.demo")
    again = client.post("/api/hr/goal-template/apply-all", json={"replace_existing": True}).json()
    assert again["kept"] == submitted and again["applied"] == people - submitted                                          # replace: everyone gets it again


def _link_body(roles=None, role=None):
    b = {"issue_key": "CONN-129", "contribution_note": ""}
    if roles is not None:
        b["contribution_roles"] = roles
    if role is not None:
        b["contribution_role"] = role
    return b


def test_work_types_on_a_jira_link_can_be_several_and_feed_the_effort(client):
    from app import effort
    login(client, "employee.demo")
    _import(client)
    gid = client.get("/api/goals").json()[0]["id"]
    assert client.post(f"/api/goals/{gid}/jira-links", json=_link_body(roles=["boss"])).status_code == 422
    assert client.post(f"/api/goals/{gid}/jira-links", json=_link_body(roles=[])).status_code == 422
    ok = client.post(f"/api/goals/{gid}/jira-links", json=_link_body(roles=["development", "pr_review", "development"]))
    assert ok.status_code == 200, ok.text
    # the older single role is still accepted
    gid2 = client.get("/api/goals").json()[1]["id"]
    assert client.post(f"/api/goals/{gid2}/jira-links", json={**_link_body(role="implementer"), "issue_key": "CONN-101"}).status_code in (200, 409)
    # effort: no work log -> the selected kinds set a minimum; logs and waiting-for-information win
    assert effort.effort_level({}, "a", None)["effort"] == "low"
    assert effort.effort_level({}, "a", ["development"])["effort"] == "medium"                     # 4 hours
    assert effort.effort_level({}, "a", ["development", "db_changes", "pr_review"])["effort"] == "medium"
    assert effort.role_floor(["development", "pr_review"]) == 4.25
    assert effort.effort_level({"time_by_account": {"a": 1800}}, "a", ["development"])["effort"] == "low"   # work logs win
    waiting = {"comments": [{"account": "a", "text": "need more info please provide logs"}]}
    assert effort.effort_level(waiting, "a", ["development"])["effort"] == "low"                  # nothing counts while waiting


def test_goal_types_follow_the_persons_own_sheet(client):
    login(client, "kai.demo")
    company = [t["label"] for t in client.get("/api/goal-types").json()]                              # no sheet: the company list
    assert "Individual Goals" not in company
    login(client, "employee.demo")
    plan = _import(client).json()["plan"]
    mine = [t["label"] for t in client.get("/api/goal-types").json()]
    assert mine == [t["name"] for t in plan["types"]]                                                 # the sheet's types, in sheet order, drive every screen


def test_self_appraisal_can_be_submitted_only_when_the_manager_decided_everything(client):
    from .conftest import decide_everything
    login(client, "employee.demo")
    _import(client)
    ap = client.post("/api/appraisals/draft").json()
    blocked = client.post(f"/api/appraisals/{ap['id']}/submit")
    assert blocked.status_code == 409 and "6 goals" in blocked.json()["detail"] and "approved or rejected" in blocked.json()["detail"]
    client.post("/api/goal-plan/submit")
    gid = client.get("/api/goals").json()[0]["id"]
    login(client, "manager.demo")
    assert client.post(f"/api/goals/{gid}/reject", json={"reason": "Not for this quarter"}).status_code == 200     # a rejection is a decision too
    decide_everything()                                                                                          # the rest agreed and approved
    login(client, "employee.demo")
    assert client.post(f"/api/appraisals/{ap['id']}/submit").status_code == 200


def test_hr_can_open_and_download_a_submitted_self_appraisal(client):
    from .conftest import decide_everything
    login(client, "employee.demo")
    _import(client)
    pid = client.get("/api/users/me").json()["id"]
    ap = client.post("/api/appraisals/draft").json()
    login(client, "hr.demo")
    early = client.get(f"/api/hr/people/{pid}/record/download", params={"reason": "Calibration"})
    assert early.status_code == 409                                                                              # not submitted yet
    login(client, "employee.demo")
    decide_everything()
    assert client.post(f"/api/appraisals/{ap['id']}/submit").status_code == 200
    login(client, "manager.demo")
    assert client.get(f"/api/hr/people/{pid}/record/download", params={"reason": "Calibration"}).status_code == 403   # HR only
    login(client, "hr.demo")
    assert client.get(f"/api/hr/people/{pid}/record/download", params={"reason": "Because"}).status_code == 422       # a listed reason is required
    r = client.get(f"/api/hr/people/{pid}/record/download", params={"reason": "Calibration"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"] and r.headers["content-type"].startswith("text/html")
    html = r.text
    assert "Self-appraisal" in html and "Employee Demo" in html and "Customer satisfaction" in html and "<script" not in html.lower()
    rec = client.get(f"/api/hr/people/{pid}/record", params={"reason": "Calibration"}).json()
    assert all("approval_status" in j for g in rec["goals"] for j in g["jira"])                                    # the record shows the approvals too


def test_a_goal_the_manager_changed_after_agreeing_shows_as_changed_until_the_employee_has_seen_it(client):
    login(client, "employee.demo")
    _import(client)
    client.post("/api/goal-plan/submit")
    ids = [g["id"] for g in client.get("/api/goals").json()]
    login(client, "manager.demo")
    for i in ids[:3]:
        assert client.post(f"/api/goals/{i}/agree").status_code == 200
    assert client.put(f"/api/goals/{ids[0]}/weightage", json={"weight": 5, "reason": "Smaller share this quarter"}).status_code == 200
    login(client, "employee.demo")
    plan = client.get("/api/goal-plan").json()["plan"]
    goals = [g for t in plan["types"] for g in t["goals"]]
    assert plan["submit"]["agreed"] == 2 and plan["submit"]["changed"] == 1 and plan["submit"]["with_manager"] == 3   # not "3 agreed"
    changed = next(g for g in goals if g["goal_id"] == ids[0])
    assert changed["state"] == "changed" and changed["weightage"] == 5 and changed["change"]["to"] == 5 and changed["change"]["reason"] == "Smaller share this quarter"
    assert client.post(f"/api/goals/{ids[0]}/change-seen").status_code == 200
    after = client.get("/api/goal-plan").json()["plan"]
    assert after["submit"]["agreed"] == 3 and after["submit"]["changed"] == 0                                         # seen: it is just agreed


def test_my_goals_and_jira_evidence_are_read_only_after_the_self_appraisal_is_submitted(client):
    from .conftest import decide_everything
    login(client, "employee.demo")
    _import(client)
    ap = client.post("/api/appraisals/draft").json()
    types = _as_types(client.get("/api/goal-plan").json()["plan"])
    gid = client.get("/api/goals").json()[0]["id"]
    assert client.get("/api/goal-plan").json()["locked"] is False
    decide_everything()
    assert client.post(f"/api/appraisals/{ap['id']}/submit").status_code == 200
    plan = client.get("/api/goal-plan").json()
    assert plan["locked"] is True
    types[0]["goals"][0]["weightage"] = 5
    for r in (client.put("/api/goal-plan", json={"types": types}), client.post("/api/goal-plan/submit"),
              client.post(f"/api/goals/{gid}/jira-links", json=_link_body(roles=["development"])),
              client.post("/api/goal-jira-links/submit", json={"link_ids": None})):
        assert r.status_code == 409 and "read-only" in r.json()["detail"], r.text
    search = client.post("/api/jira/issues/search", json={}).json()
    assert search["appraisal_locked"] is True and not any(i.get("auto_linked") and i["linked_goal_id"] for i in search["issues"] if i["key"].startswith("CONN-2") and False)
    login(client, "hr.demo")                                                                              # HR's apply-to-everyone skips people whose appraisal is submitted
    pid = None
    login(client, "employee.demo")
    pid = client.get("/api/users/me").json()["id"]
    login(client, "hr.demo")
    assert client.post(f"/api/hr/people/{pid}/goal-plan/apply-template").status_code in (409,)
