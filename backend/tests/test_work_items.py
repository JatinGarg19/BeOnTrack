"""Self-appraisal step 1: AI-drafted, employee-edited 1-2 line descriptions of each linked Jira issue."""
from app.ai import work_summary

from .conftest import login


def _items(client):
    return client.get("/api/appraisals/work-items").json()


def test_describe_all_then_edit_and_draft_uses_the_employees_words(client):
    login(client, "employee.demo")
    before = _items(client)
    assert before["items"] and not before["locked"]
    r = client.post("/api/appraisals/work-items/describe", json={}).json()
    usable = [i for i in r["items"] if not i["flagged"]]
    assert r["described"] == len(usable) and all(i["description"] and i["source"] == "ai" for i in usable)
    assert all(len(i["description"].split()) <= work_summary.MAX_WORDS for i in usable)
    # a second "describe all" only fills gaps, so it changes nothing
    assert client.post("/api/appraisals/work-items/describe", json={}).json()["described"] == 0
    first = usable[0]
    mine = "I added retry handling with back-off and wrote the tests that cover it."
    saved = client.put(f"/api/appraisals/work-items/{first['link_id']}", json={"description": mine}).json()
    assert saved["description"] == mine and saved["source"] == "employee"
    ap = client.post("/api/appraisals/draft").json()
    assert mine in [c["text"] for g in ap["goals"] for c in g["claims"]]  # the draft uses the edited description
    # an explicit rewrite replaces the employee's text with a new AI draft
    redone = client.post("/api/appraisals/work-items/describe", json={"link_ids": [first["link_id"]]}).json()
    assert next(i for i in redone["items"] if i["link_id"] == first["link_id"])["source"] == "ai"


def test_descriptions_are_owner_only_and_validated(client):
    login(client, "employee.demo")
    link_id = _items(client)["items"][0]["link_id"]
    too_long = client.put(f"/api/appraisals/work-items/{link_id}", json={"description": "x" * 451})
    assert too_long.status_code == 422
    cleared = client.put(f"/api/appraisals/work-items/{link_id}", json={"description": ""}).json()
    assert cleared["description"] is None and cleared["source"] is None
    login(client, "manager.demo")
    assert client.put(f"/api/appraisals/work-items/{link_id}", json={"description": "Manager text"}).status_code == 404
    assert client.post("/api/appraisals/work-items/describe", json={"link_ids": [link_id]}).status_code == 404
    assert link_id not in [i["link_id"] for i in _items(client)["items"]]


def test_descriptions_lock_after_submit(client):
    login(client, "employee.demo")
    link_id = _items(client)["items"][0]["link_id"]
    ap = client.post("/api/appraisals/draft").json()
    from .conftest import decide_everything
    decide_everything()
    assert client.post(f"/api/appraisals/{ap['id']}/submit").status_code == 200
    assert _items(client)["locked"] is True
    assert client.put(f"/api/appraisals/work-items/{link_id}", json={"description": "Too late"}).status_code == 409
    assert client.post("/api/appraisals/work-items/describe", json={}).status_code == 409


def test_bad_model_text_falls_back_to_rules(client, monkeypatch):
    """Invented numbers, rating words, too many sentences or unknown refs never reach the employee."""
    login(client, "employee.demo")
    from app import api
    from app.ai.provider import FakeProvider

    class Bad(FakeProvider):
        def complete_json(self, system, user, schema, context=None):
            if "descriptions" in schema["properties"]:
                items = context["items"]
                bad = ["I cut errors by 87% for every customer.", "I did outstanding work, better than my colleagues.",
                       "One. Two. Three. Four sentences here."]
                return {"descriptions": [{"ref": i["ref"], "text": bad[n % 3]} for n, i in enumerate(items)] +
                                       [{"ref": "jira:CONN-999", "text": "I worked on something else."}]}
            return super().complete_json(system, user, schema, context)
    monkeypatch.setattr(api, "get_provider", lambda: Bad())
    r = client.post("/api/appraisals/work-items/describe", json={}).json()
    usable = [i for i in r["items"] if not i["flagged"]]
    assert usable and all(i["source"] == "rules" for i in usable)
    assert all("87" not in i["description"] and "outstanding" not in i["description"] for i in usable)


def test_model_unavailable_still_gives_editable_descriptions(client, monkeypatch):
    login(client, "employee.demo")
    from app import api
    from app.ai.provider import FakeProvider, ModelUnavailable

    class Down(FakeProvider):
        def complete_json(self, *a, **k):
            raise ModelUnavailable("Claude rate limit reached; try again shortly.")
    monkeypatch.setattr(api, "get_provider", lambda: Down())
    r = client.post("/api/appraisals/work-items/describe", json={}).json()
    assert r["note"] and all(i["source"] == "rules" for i in r["items"] if not i["flagged"])


def test_home_reminder_points_to_describing_work_not_follow_up_questions(client):
    login(client, "employee.demo")
    client.post("/api/appraisals/draft")
    texts = [r["text"] for r in client.get("/api/coach").json()["reminders"]]
    assert not any("follow-up question" in t for t in texts)
    assert any(t.startswith("Describe ") and "linked Jira issue" in t for t in texts)
    client.post("/api/appraisals/work-items/describe", json={})
    texts = [r["text"] for r in client.get("/api/coach").json()["reminders"]]
    assert any("ready to review and submit" in t for t in texts)


def test_fixed_rule_text_passes_its_own_checks():
    item = {"ref": "jira:CONN-101", "key": "CONN-101", "summary": "Add retry handling for timeout errors", "status": "Done",
            "contribution_role": "reviewer", "contribution_note": ""}
    text = work_summary.fallback(item)
    assert text.startswith("I reviewed CONN-101") and work_summary.acceptable(text, item)
