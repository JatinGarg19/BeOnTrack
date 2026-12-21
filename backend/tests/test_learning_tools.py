"""Learning Guide tools: study notes, flashcards, practice with feedback, weak areas, smarter search and the Sources panel."""
from .conftest import login


def _new_goal(client, title="Learn to write automation scripts in Python"):
    return client.post("/api/goals", json={"title": title, "category": "Personal Goals", "weight": 0}).json()["id"]


def test_study_notes_are_cited_and_show_sources(client):
    login(client, "employee.demo")
    gid = _new_goal(client)
    n = client.post("/api/learning/notes", json={"goal_id": gid}).json()
    assert len(n["key_points"]) >= 2 and all(p["basis"] == "library" and p["sources"][0]["doc"] for p in n["key_points"])
    r = n["retrieval"]
    assert r["retrieved"] and r["used"] >= 1 and all("score" in x and "used" in x for x in r["retrieved"])
    assert n["check_questions"]


def test_invented_citations_are_dropped_from_notes(client, monkeypatch):
    login(client, "employee.demo")
    from app import api
    from app.ai.provider import FakeProvider

    class Invents(FakeProvider):
        def complete_json(self, system, user, schema, context=None):
            if "key_points" in schema["properties"]:
                real = context["passages"][0]["id"]
                return {"key_points": [{"text": "Real point.", "sources": [real]}, {"text": "Made-up point.", "sources": ["nope#nothing"]}],
                        "worked_example": [], "common_mistakes": [], "check_questions": []}
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: Invents())
    n = client.post("/api/learning/notes", json={"topic": "python automation scripts"}).json()
    assert [p["basis"] for p in n["key_points"]] == ["library", "general"] and n["key_points"][1]["sources"] == []


def test_flashcards_are_saved_and_marked_by_the_owner_only(client):
    login(client, "employee.demo")
    gid = _new_goal(client, "Learn about business rules and rule engines")
    s = client.post("/api/learning/flashcards", json={"goal_id": gid}).json()
    assert 4 <= len(s["cards"]) <= 10 and all(c["source"]["doc"] == "rules-engine-concepts" for c in s["cards"])
    s = client.put(f"/api/learning/flashcards/{s['id']}/cards/0", json={"status": "review"}).json()
    s = client.put(f"/api/learning/flashcards/{s['id']}/cards/1", json={"status": "knew"}).json()
    assert s["counts"]["review"] == 1 and s["counts"]["knew"] == 1
    assert client.get(f"/api/learning/goals/{gid}/flashcards").json()["set"]["id"] == s["id"]
    login(client, "manager.demo")
    assert client.put(f"/api/learning/flashcards/{s['id']}/cards/2", json={"status": "knew"}).status_code == 404
    assert client.get(f"/api/learning/goals/{gid}/flashcards").status_code == 403


def test_practice_feedback_has_no_score_and_refuses_secrets(client):
    login(client, "employee.demo")
    gid = _new_goal(client)
    p = client.post("/api/learning/practice", json={"goal_id": gid}).json()
    assert p["task"]["task"] and len(p["task"]["success_criteria"]) >= 2 and p["feedback"] is None
    bad = client.post(f"/api/learning/practice/{p['id']}/attempt", json={"attempt": "import os\npassword = 'hunter2secret'\n"})
    assert bad.status_code == 422 and "password or key" in bad.json()["detail"]
    good = client.post(f"/api/learning/practice/{p['id']}/attempt",
                       json={"attempt": "I wrote a script with argparse, logging and a --dry-run flag that renames sample files safely."}).json()
    fb = good["feedback"]
    assert fb["criteria"] and all(c["met"] in ("yes", "partly", "no") for c in fb["criteria"])
    assert not any(k in str(fb).lower() for k in ("score", "grade", "rating"))
    assert client.get(f"/api/learning/goals/{gid}/practice").json()["practice"]["attempt"].startswith("I wrote")
    login(client, "manager.demo")
    assert client.post(f"/api/learning/practice/{p['id']}/attempt", json={"attempt": "x"}).status_code == 404


def test_weak_areas_come_from_quiz_and_flashcard_results(client):
    login(client, "employee.demo")
    gid = _new_goal(client, "Learn about business rules and rule engines")
    empty = client.get(f"/api/learning/goals/{gid}/weak-areas").json()
    assert empty["sections"] == [] and "first" in empty["note"]
    q = client.post("/api/learning/quiz", json={"goal_id": gid}).json()
    client.post(f"/api/learning/quiz/{q['id']}/answers", json={"answers": [3] * len(q["questions"])})  # deliberately wrong-ish
    s = client.post("/api/learning/flashcards", json={"goal_id": gid}).json()
    client.put(f"/api/learning/flashcards/{s['id']}/cards/0", json={"status": "review"})
    w = client.get(f"/api/learning/goals/{gid}/weak-areas").json()
    assert w["sections"] and all(x["missed"] >= 1 and x["doc"] for x in w["sections"])
    assert w["next_steps"] and w["source"] == "ai" and all(st["sources"] for st in w["next_steps"])


def test_smarter_search_adds_terms_only_when_plain_search_misses(client):
    login(client, "employee.demo")
    plain = client.post("/api/learning/ask", json={"question": "How should a Python automation script handle errors?"}).json()
    assert plain["retrieval"]["added_terms"] == []  # the plain search already found enough
    rewritten = client.post("/api/learning/ask", json={"question": "What should I do about exceptions?"}).json()
    r = rewritten["retrieval"]
    assert "error" in r["added_terms"] and r["retrieved"], r  # the AI's keywords found material the words alone did not
    assert rewritten["in_library"] is not None


def test_removing_a_draft_goal_removes_its_learning_material(client):
    login(client, "employee.demo")
    gid = _new_goal(client)
    client.post(f"/api/learning/goals/{gid}/plan")
    client.post("/api/learning/flashcards", json={"goal_id": gid})
    client.post("/api/learning/practice", json={"goal_id": gid})
    client.post("/api/learning/quiz", json={"goal_id": gid})
    assert client.delete(f"/api/goals/{gid}").status_code == 200
    # SQLite in tests does not enforce foreign keys (Postgres does), so check directly that nothing points at the goal any more.
    from sqlalchemy import func, select
    from app import db
    from app.models import LearningCards, LearningPlan, LearningPractice, LearningQuiz
    with db.session() as s:
        assert all(s.scalar(select(func.count()).select_from(m).where(m.goal_id == gid)) == 0
                   for m in (LearningPlan, LearningQuiz, LearningCards, LearningPractice))
