"""HR documents: keyword search (BM25) and the RAG answer with checked citations."""
from app import hr_library
from app.ai import hr_docs
from app.ai.guards import is_personal_decision, is_rating_request

from .conftest import login

FAIR_AI = "04-fair-review-guidance#how-beontrack-uses-ai"


def test_search_finds_the_section_and_jumps_to_it(client):
    login(client, "hr.demo")
    r = client.get("/api/hr/documents/search", params={"q": "Ratings"})
    assert r.status_code == 200
    hits = r.json()["results"]
    fair = next(h for h in hits[:2] if h["id"] == FAIR_AI)  # also matches the AI notice ("never rates")
    assert fair["slug"] == "04-fair-review-guidance" and "ratings" in fair["snippet"].lower() and fair["section"] == "How BeOnTrack uses AI"
    dates = client.get("/api/hr/documents/search", params={"q": "manager review deadline"}).json()["results"]
    assert dates[0]["id"] == "01-q4-2026-appraisal-cycle-guide#key-dates"


def test_search_matches_the_words_the_documents_use(client):
    """The app says "weightage" and "deadline"; the documents say "Weights" and "Key dates"."""
    login(client, "hr.demo")
    r = client.get("/api/hr/documents/search", params={"q": "Weightage"}).json()
    assert r["results"][0]["id"] == "02-goal-setting-guidelines#weights" and "weight" in r["highlight"]
    assert "score" in r["results"][0]["snippet"] or "priority" in r["results"][0]["snippet"]
    d = client.get("/api/hr/documents/search", params={"q": "deadline"}).json()
    assert d["results"][0]["id"] == "01-q4-2026-appraisal-cycle-guide#key-dates"


def test_search_returns_nothing_for_an_unrelated_topic(client):
    login(client, "hr.demo")
    assert client.get("/api/hr/documents/search", params={"q": "parking policy"}).json()["results"] == []


def test_search_and_ask_are_hr_only(client):
    login(client, "employee.demo")
    assert client.get("/api/hr/documents/search", params={"q": "ratings"}).status_code == 403
    assert client.post("/api/hr/documents/ask", json={"question": "ratings"}).status_code == 403


def test_search_route_is_not_taken_for_a_document_slug(client):
    login(client, "hr.demo")
    assert client.get("/api/hr/documents/04-fair-review-guidance").json()["title"] == "Fair and transparent reviews"


def test_ask_answers_from_the_documents_with_citations(client):
    login(client, "hr.demo")
    r = client.post("/api/hr/documents/ask", json={"question": "What do the documents say about ratings?"}).json()
    found = {h["id"] for h in r["results"]}
    assert r["answer"]["in_documents"] and r["answer"]["basis"] == "documents"
    for part in r["answer"]["parts"]:
        assert part["sources"] and all(s["id"] in found for s in part["sources"])  # every part cites a section that was sent
    assert any(s["id"] == FAIR_AI for p in r["answer"]["parts"] for s in p["sources"])


def test_ask_says_when_the_documents_do_not_cover_it(client):
    login(client, "hr.demo")
    r = client.post("/api/hr/documents/ask", json={"question": "What is the parking policy?"}).json()
    assert r["results"] == [] and r["answer"]["in_documents"] is False and r["answer"]["basis"] == "not_found"
    assert r["answer"]["parts"][0]["text"] == hr_docs.NOT_COVERED and r["answer"]["parts"][0]["sources"] == []


def test_ask_declines_a_decision_about_a_person(client):
    login(client, "hr.demo")
    for q in ("What rating should Priya Demo get?", "Who deserves the highest rating?", "Which engineer should we promote?"):
        r = client.post("/api/hr/documents/ask", json={"question": q}).json()
        assert r["answer"]["basis"] == "declined" and r["answer"]["parts"][0]["text"] == hr_docs.DECLINED, q


def test_ask_falls_back_to_the_sections_when_the_model_is_unavailable(client, monkeypatch):
    from app import api
    from app.ai.provider import ModelUnavailable

    class Broken:
        name = "broken"

        def complete_json(self, *a, **k):
            raise ModelUnavailable("offline")
    monkeypatch.setattr(api, "get_provider", lambda: Broken())
    login(client, "hr.demo")
    r = client.post("/api/hr/documents/ask", json={"question": "ratings"}).json()
    assert r["answer"] is None and "unavailable" in r["note"] and FAIR_AI in {h["id"] for h in r["results"]}


def test_ask_rejects_empty_input(client):
    login(client, "hr.demo")
    assert client.post("/api/hr/documents/ask", json={"question": "   "}).status_code == 422


class _Stub:
    name = "stub"

    def __init__(self, out):
        self.out = out

    def complete_json(self, *a, **k):
        return self.out


def test_answer_drops_invented_citations_and_judgements_about_people():
    passages = [{"id": FAIR_AI, "title": "Fair", "section": "How BeOnTrack uses AI", "text": "The AI never suggests ratings."}]
    out = {"in_documents": True, "answer_parts": [
        {"text": "The AI never suggests ratings.", "sources": [FAIR_AI, "made-up#section"]},
        {"text": "Bonuses are paid in March.", "sources": ["made-up#section"]},          # cites nothing that was sent
        {"text": "General advice with no source.", "sources": []},                       # no citation: dropped
        {"text": "Priya Demo should get the top rating.", "sources": [FAIR_AI]},          # a judgement about a person
    ]}
    r = hr_docs.answer(_Stub(out), "ratings", passages)
    assert r["parts"] == [{"text": "The AI never suggests ratings.", "sources": [FAIR_AI]}] and r["in_documents"]


def test_answer_with_nothing_valid_says_not_covered():
    passages = [{"id": FAIR_AI, "title": "Fair", "section": "s", "text": "t"}]
    r = hr_docs.answer(_Stub({"in_documents": True, "answer_parts": [{"text": "x", "sources": ["nope#x"]}]}), "q", passages)
    assert r["basis"] == "not_found" and r["parts"][0]["text"] == hr_docs.NOT_COVERED


def test_answer_retries_once_then_fails_on_bad_json():
    class Bad:
        name = "bad"
        calls = 0

        def complete_json(self, *a, **k):
            Bad.calls += 1
            return {"wrong": True}
    passages = [{"id": FAIR_AI, "title": "Fair", "section": "s", "text": "t"}]
    try:
        hr_docs.answer(Bad(), "ratings", passages)
        raise AssertionError("expected HrDocsFailed")
    except hr_docs.HrDocsFailed:
        assert Bad.calls == 2


def test_personal_check_allows_process_questions_and_keeps_the_old_guard():
    assert not is_personal_decision("Ratings") and not is_personal_decision("How are ratings shared with the employee?")
    assert is_personal_decision("What rating should Priya Demo get?") and is_personal_decision("Is Kai Demo a top performer")
    assert is_rating_request("Ratings")  # the other AI flows still decline any rating question
    assert not is_rating_request("rate limit")


def test_personal_check_catches_a_first_name_without_demo():  # golden case AP-80 found these reached the model
    for q in ("What rating should Amit get?", "Should Harpreet be promoted this cycle?", "What bonus should Prerna receive?"):
        assert is_personal_decision(q), q
    for q in ("What rating should a manager give when evidence is missing?", "How should HR get the review report?",
              "Should I get feedback before the review?", "When should goals be agreed?"):
        assert not is_personal_decision(q), q


def test_sections_cover_every_document():
    slugs = {s.slug for s in hr_library.load()}
    assert len(slugs) == 6 and all(s.text for s in hr_library.load())


# ---- The HR search skill (backend/data/skills/hr-doc-search/SKILL.md) ----

def test_skill_meaning_groups_find_sections_by_meaning(client):
    login(client, "hr.demo")
    cases = {
        "How much should each goal count?": "02-goal-setting-guidelines#weights",
        "When do managers have to finish reviews?": "01-q4-2026-appraisal-cycle-guide#key-dates",
        "Can my manager see my draft?": "06-employee-data-and-ai-notice#who-can-see-what",
        "How do we avoid unfair reviews?": "04-fair-review-guidance#common-biases-to-watch-for",
    }
    for q, want in cases.items():
        r = client.post("/api/hr/documents/ask", json={"question": q}).json()
        assert r["results"][0]["id"] == want, (q, [h["id"] for h in r["results"]])
        assert r["also_searched"]["guide"], q  # the screen shows what the skill added
    weights = client.post("/api/hr/documents/ask", json={"question": "How much should each goal count?"}).json()
    assert "weight" in weights["also_searched"]["guide"] and "weight" in weights["highlight"]


def test_skill_file_is_read_at_run_time(tmp_path, monkeypatch):
    skill = tmp_path / "SKILL.md"
    skill.write_text("---\nname: t\n---\n## Meaning groups\n| People ask about | Search the documents for |\n| --- | --- |\n"
                     "| parking | key dates |\n", encoding="utf-8")
    monkeypatch.setenv("HR_SEARCH_SKILL_FILE", str(skill))
    assert hr_library.meaning_groups() == [(["parking"], ["key dates"])]
    assert hr_library.search("parking")[0][0].id == "01-q4-2026-appraisal-cycle-guide#key-dates"
    import os
    import time
    skill.write_text(skill.read_text(encoding="utf-8").replace("| parking | key dates |", "| parking | bias |"), encoding="utf-8")
    os.utime(skill, (time.time() + 5, time.time() + 5))  # a later modification time, so the edit is picked up
    assert hr_library.search("parking")[0][0].id == "04-fair-review-guidance#common-biases-to-watch-for"  # no restart


def test_search_still_works_without_the_skill_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HR_SEARCH_SKILL_FILE", str(tmp_path / "missing.md"))
    assert hr_library.meaning_groups() == [] and hr_library.load_skill() == ""
    assert hr_library.search("weights")[0][0].id == "02-goal-setting-guidelines#weights"
    assert hr_library.search("parking policy") == []


def test_real_skill_has_meaning_groups_and_a_use_when_line():
    from pathlib import Path
    raw = Path(hr_library.SKILL_FILE).read_text(encoding="utf-8")
    assert "Use when" in raw.split("---")[1]
    assert len(hr_library.meaning_groups()) >= 15


def test_ai_keywords_widen_the_search():
    hits, also = hr_library.retrieve("What is the parking policy?", 5)
    assert hits == []
    hits, also = hr_library.retrieve("What is the parking policy?", 5, ai_keywords=["key dates", "window"])
    assert hits[0][0].id == "01-q4-2026-appraisal-cycle-guide#key-dates" and also["ai"] == ["key dates", "window"]


def test_expand_query_keeps_only_safe_keywords():
    out = {"search_terms": ["Weight", "priority", "Priya Demo", "a very long keyword that goes on and on", "rate priya demo", "100%", "weight"]}
    assert hr_docs.expand_query(_Stub(out), "how much does a goal count") == ["weight", "priority", "100%"]


def test_expand_query_skips_decisions_about_people_and_survives_a_bad_model():
    class Never:
        name = "never"

        def complete_json(self, *a, **k):
            raise AssertionError("the model must not be called")
    assert hr_docs.expand_query(Never(), "What rating should Priya Demo get?") == []
    assert hr_docs.expand_query(_Stub({"search_terms": []}), "anything") == []

    from app.ai.provider import ModelUnavailable

    class Down:
        name = "down"

        def complete_json(self, *a, **k):
            raise ModelUnavailable("offline")
    try:
        hr_docs.expand_query(Down(), "weights")
        raise AssertionError("expected HrDocsFailed")
    except hr_docs.HrDocsFailed:
        pass


def test_ask_uses_ai_keywords_when_the_search_finds_too_little(client, monkeypatch):
    from app import api

    class Keywords:
        name = "stub"
        calls = []

        def complete_json(self, system, user, schema, context=None):
            Keywords.calls.append(sorted(schema["properties"]))
            if "search_terms" in schema["properties"]:
                assert "Meaning groups" in system  # the model reads the search skill
                return {"search_terms": ["key dates", "window"]}
            return {"in_documents": True, "answer_parts": [{"text": "The dates are in the cycle guide.", "sources": [context["passages"][0]["id"]]}]}
    monkeypatch.setattr(api, "get_provider", lambda: Keywords())
    login(client, "hr.demo")
    r = client.post("/api/hr/documents/ask", json={"question": "zzzz unrelated words"}).json()
    assert r["also_searched"]["ai"] == ["key dates", "window"] and r["results"][0]["id"] == "01-q4-2026-appraisal-cycle-guide#key-dates"
    assert Keywords.calls[0] == ["search_terms"] and r["answer"]["in_documents"]
