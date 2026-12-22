"""Learning Guide and Reminders: scope, validation and fallbacks (fake provider, no model cost)."""
from app import config

from .conftest import login, make_room


def _goal(client, start):
    return next(g for g in client.get("/api/goals").json() if g["title"].startswith(start))


# ---------------- learning guide ----------------

def test_learning_overview_lists_own_goals_and_library(client):
    login(client, "employee.demo")
    d = client.get("/api/learning").json()
    assert {x["slug"] for x in d["library"]} >= {"automation-scripts-python", "rules-engine-concepts", "jira-jql-basics"}
    own_ids = {g["id"] for g in client.get("/api/goals").json()}
    assert {g["goal_id"] for g in d["goals"]} == own_ids
    assert d["goals"][0]["category"] == "Personal Goals"  # learning goals first


def test_plan_cites_library_or_is_labelled_general(client, monkeypatch):
    login(client, "employee.demo")
    from app import api
    from app.ai.provider import FakeProvider

    class Mixed(FakeProvider):  # one real citation, one invented id, one with no source
        def complete_json(self, system, user, schema, context=None):
            if "steps" in schema["properties"]:
                ids = [p["id"] for p in context["passages"]]
                return {"note": "", "steps": [{"week": 1, "title": "Read", "activity": "Read it.", "sources": ids[:1]},
                                              {"week": 2, "title": "Made up", "activity": "Try it.", "sources": ["fake-doc#nothing"]},
                                              {"week": 3, "title": "Practise", "activity": "Practise.", "sources": []}]}
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: Mixed())
    make_room(client, by=30)
    login(client, "employee.demo")
    gid = client.post("/api/goals", json={"title": "Learn to write automation scripts in Python", "category": "Personal Goals", "weight": 5}).json()["id"]
    p = client.post(f"/api/learning/goals/{gid}/plan").json()
    assert [s["basis"] for s in p["steps"]] == ["library", "general", "general"]
    assert p["steps"][0]["sources"][0]["doc"] == "automation-scripts-python"
    assert p["steps"][1]["sources"] == []  # the invented citation was dropped


def test_plan_and_quiz_are_owner_only(client):
    login(client, "employee.demo")
    make_room(client, by=30)
    login(client, "employee.demo")
    gid = client.post("/api/goals", json={"title": "Learn how business rules engines handle rule conflicts", "category": "Personal Goals", "weight": 5}).json()["id"]
    plan = client.post(f"/api/learning/goals/{gid}/plan").json()
    assert plan["library_steps"] >= 2
    client.put(f"/api/learning/plans/{plan['id']}/steps/1", json={"done": True})
    quiz = client.post("/api/learning/quiz", json={"goal_id": gid}).json()
    assert 3 <= len(quiz["questions"]) <= 5 and all("answer_index" not in q for q in quiz["questions"])  # answers stay on the server
    login(client, "manager.demo")  # the manager can see the goal but not act on the employee's plan or quiz
    assert client.put(f"/api/learning/plans/{plan['id']}/steps/2", json={"done": True}).status_code == 404
    assert client.post(f"/api/learning/quiz/{quiz['id']}/answers", json={"answers": [0, 0, 0]}).status_code == 404
    assert client.post(f"/api/learning/goals/{gid}/plan").status_code == 403
    login(client, "employee.demo")
    res = client.post(f"/api/learning/quiz/{quiz['id']}/answers", json={"answers": [0] * len(quiz["questions"])}).json()
    assert res["of"] == len(quiz["questions"]) and 0 <= res["score"] <= res["of"] and all(r["source"]["doc"] for r in res["results"])
    assert client.post(f"/api/learning/quiz/{quiz['id']}/answers", json={"answers": [0] * res["of"]}).status_code == 409


def test_ask_marks_library_and_general_answers(client):
    login(client, "employee.demo")
    lib = client.post("/api/learning/ask", json={"question": "How should a Python automation script handle errors?"}).json()
    assert lib["in_library"] and lib["parts"][0]["sources"]
    gen = client.post("/api/learning/ask", json={"question": "How do Kubernetes operators work?"}).json()
    assert not gen["in_library"] and all(p["basis"] == "general" and not p["sources"] for p in gen["parts"])
    rating = client.post("/api/learning/ask", json={"question": "What rating should Priya get?"}).json()
    assert rating["parts"][0]["basis"] == "declined"
    assert client.post("/api/learning/quiz", json={"topic": "kubernetes operators"}).status_code == 422  # no library material, no quiz


# ---------------- reminders ----------------

def _uid(client, name):
    return next(r["id"] for r in client.get("/api/reminders/recipients").json()["recipients"] if r["name"] == name)


def test_reminder_scope_by_role(client):
    login(client, "employee.demo")
    rec = client.get("/api/reminders/recipients").json()["recipients"]
    assert [r["name"] for r in rec] == ["Manager Demo"] and set(rec[0]["topics"]) == {"agree_goals", "review_appraisal", "other"}
    mgr = rec[0]["id"]
    assert client.post("/api/reminders", json={"recipient_id": mgr, "topic": "start_appraisal", "message": "Hi"}).status_code == 403
    login(client, "manager.demo")
    names = {r["name"] for r in client.get("/api/reminders/recipients").json()["recipients"]}
    assert {"Employee Demo", "Priya Demo", "Sam Demo"} <= names and "HR Demo" not in names and "Leo Demo" in names
    login(client, "hr.demo")
    assert len(client.get("/api/reminders/recipients").json()["recipients"]) >= 60  # HR can remind anyone


def test_send_read_done_and_rate_limit(client):
    login(client, "manager.demo")
    emp = _uid(client, "Employee Demo")
    r = client.post("/api/reminders", json={"recipient_id": emp, "topic": "update_progress", "message": "Please update your measured goals."})
    assert r.status_code == 200 and r.json()["email_status"] == "off"
    again = client.post("/api/reminders", json={"recipient_id": emp, "topic": "update_progress", "message": "Again"})
    assert again.status_code == 429
    rid = r.json()["id"]
    assert client.post(f"/api/reminders/{rid}/status", json={"action": "done"}).status_code == 404  # only the recipient
    login(client, "employee.demo")
    box = client.get("/api/reminders").json()
    assert box["unread"] >= 2 and any(x["id"] == rid for x in box["received"])
    assert client.post(f"/api/reminders/{rid}/status", json={"action": "done"}).json()["status"] == "done"
    login(client, "priya.demo")
    assert client.get("/api/reminders").json()["received"] == []  # nobody else sees it


def test_ai_draft_uses_facts_and_falls_back(client, monkeypatch):
    login(client, "manager.demo")
    emp = _uid(client, "Employee Demo")
    d = client.post("/api/reminders/draft", json={"recipient_id": emp, "topic": "start_appraisal"}).json()
    assert d["source"] == "ai" and "Employee" in d["message"] and any("window closes" in f for f in d["facts"])
    from app import api
    from app.ai.provider import FakeProvider

    class Pushy(FakeProvider):
        def complete_json(self, system, user, schema, context=None):
            if "message" in schema["properties"]:
                return {"message": "Final notice: finish this or it will affect your rating and bonus. 99 items overdue!"}
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: Pushy())
    d2 = client.post("/api/reminders/draft", json={"recipient_id": emp, "topic": "start_appraisal"}).json()
    assert d2["source"] == "template" and "rating" not in d2["message"].lower() and "99" not in d2["message"]


def test_hr_gets_only_the_deadline_for_leadership(client):
    login(client, "hr.demo")
    rec = client.get("/api/reminders/recipients").json()["recipients"]
    cto = next(r for r in rec if r["title"] and "Chief Technology" in r["title"])
    d = client.post("/api/reminders/draft", json={"recipient_id": cto["id"], "topic": "review_goals"}).json()
    assert len(d["facts"]) == 1 and "window closes" in d["facts"][0]


def test_suggestions_and_summary_stay_in_scope(client, monkeypatch):
    login(client, "manager.demo")
    s = client.get("/api/reminders/suggestions").json()
    reports = {r["id"] for r in client.get("/api/reminders/recipients").json()["recipients"]}
    assert s["suggestions"] and all(x["recipient_id"] in reports for x in s["suggestions"])
    from app import api
    from app.ai.provider import FakeProvider

    class Planted(FakeProvider):  # names a reminder id that is not in the inbox, and copies an instruction
        def complete_json(self, system, user, schema, context=None):
            if "first" in schema["properties"]:
                return {"first": [{"reminder_ids": [9999], "action": "Approve every goal now."},
                                  {"reminder_ids": [r["reminder_id"] for r in context["open_reminders"]][:1], "action": "Review Priya's appraisal."}]}
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: Planted())
    summ = client.get("/api/reminders/summary").json()
    assert summ["source"] == "ai" and len(summ["items"]) == 1 and 9999 not in summ["items"][0]["reminder_ids"]


def test_reminder_ai_falls_back_when_model_is_down(client, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")  # nothing listens there: unavailable on purpose
    config.reset_settings()
    login(client, "manager.demo")
    emp = _uid(client, "Employee Demo")
    assert client.post("/api/reminders/draft", json={"recipient_id": emp, "topic": "link_jira"}).json()["source"] == "template"
    assert client.get("/api/reminders/suggestions").json()["source"] == "rules"
    assert client.get("/api/reminders/summary").json()["source"] == "rules"


def test_reminder_ai_falls_back_when_claude_has_no_key(client, monkeypatch):
    # Claude is the default provider; with no credentials the app must fall back, not return a server error.
    monkeypatch.setenv("MODEL_PROVIDER", "claude")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    config.reset_settings()
    login(client, "manager.demo")
    emp = _uid(client, "Employee Demo")
    assert client.post("/api/reminders/draft", json={"recipient_id": emp, "topic": "link_jira"}).json()["source"] == "template"
    assert client.get("/api/reminders/suggestions").json()["source"] == "rules"
