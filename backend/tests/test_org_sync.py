"""HR export and import of the organisation structure, using the sample files in docs/samples/org."""
import os

from .conftest import login

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "samples", "org")


def _read(name):
    return open(os.path.join(SAMPLES, name), encoding="utf-8-sig").read()


def _preview(client, text):
    return client.post("/api/hr/org/import/preview", json={"csv": text}).json()


def test_export_is_hr_only_and_round_trips(client):
    login(client, "manager.demo")
    assert client.get("/api/hr/org/export").status_code == 403
    assert client.post("/api/hr/org/import/preview", json={"csv": "x"}).status_code == 403
    login(client, "hr.demo")
    r = client.get("/api/hr/org/export")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "employee_id,name,title,department,team,location,manager_id,start_date,status"
    assert len(text.splitlines()) == 69  # 68 people plus the header
    p = _preview(client, text)
    assert p["errors"] == [] and sum(p["counts"].values()) == 0 and not p["can_apply"]  # nothing to change


def test_committed_export_sample_matches_the_seed(client):
    login(client, "hr.demo")
    exported = client.get("/api/hr/org/export").content.decode("utf-8-sig").replace("\r\n", "\n")
    assert exported == _read("organisation_export_current.csv").replace("\r\n", "\n")


def test_sample_import_previews_then_applies(client):
    login(client, "hr.demo")
    text = _read("organisation_import_sample.csv")
    p = _preview(client, text)
    assert p["errors"] == [] and p["can_apply"]
    assert p["counts"] == {"manager": 3, "update": 2, "new": 1, "rejoin": 0, "remove": 1}
    assert client.post("/api/hr/org/import/apply", json={"csv": text + "\n", "file_sha256": p["file_sha256"]}).status_code == 409  # not the previewed file
    r = client.post("/api/hr/org/import/apply", json={"csv": text, "file_sha256": p["file_sha256"]}).json()
    assert r["applied"] and r["changes"] == 7
    org = client.get("/api/hr/org").json()
    name = {x["id"]: x["name"] for x in org["people"]}
    people = {x["name"]: x for x in org["people"]}
    assert name[people["CS/PS Demo 1"]["manager_id"]] == "Omar Demo"
    assert name[people["Anya Demo"]["manager_id"]] == "Manager Demo" and people["Anya Demo"]["department"] == "Development"
    assert people["Priya Demo"]["title"] == "Lead Software Engineer" and "IT Demo 5" not in people
    again = _preview(client, text)  # re-sending the same file changes nothing
    assert again["errors"] == [] and sum(again["counts"].values()) == 0
    login(client, "manager.demo")  # the new joiner shows up in Manager Demo's team at once
    assert "Anya Demo" in {r["name"] for r in client.get("/api/reminders/recipients").json()["recipients"]}


def test_error_sample_is_blocked_with_every_problem_listed(client):
    login(client, "hr.demo")
    text = _read("organisation_import_with_errors.csv")
    p = _preview(client, text)
    assert not p["can_apply"]
    msgs = " | ".join(e["message"] for e in p["errors"])
    for expected in ("nobody.demo", "Reporting loop", "Unknown department", "Duplicate employee_id", "Cannot remove",
                     "blank manager_id", "cannot be removed by an import", "YYYY-MM-DD"):
        assert expected in msgs, expected
    assert [e["row"] for e in p["errors"]] == sorted(e["row"] for e in p["errors"])
    assert client.post("/api/hr/org/import/apply", json={"csv": text, "file_sha256": p["file_sha256"]}).status_code == 422
    assert any("not in the file and stay as they are" in w for w in p["warnings"])


def test_import_guards(client):
    login(client, "hr.demo")
    assert _preview(client, "name,manager_id\nX,y")["errors"][0]["message"].startswith("Missing required column")
    root = _preview(client, "employee_id,name,manager_id\nexecutive.demo,Executive Demo,hr.demo\n")
    assert any("top of the organisation" in e["message"] or "loop" in e["message"].lower() for e in root["errors"])
    me = _preview(client, "employee_id,name,manager_id,status\nhr.demo,HR Demo,executive.demo,inactive\n")
    assert me["errors"] and not me["can_apply"]
    big = "employee_id,name,manager_id\n" + "x" * 1_000_100
    assert client.post("/api/hr/org/import/preview", json={"csv": big}).status_code == 413


def test_export_neutralises_spreadsheet_formulas(client):
    login(client, "hr.demo")
    mgr = next(p["id"] for p in client.get("/api/hr/org").json()["people"] if p["name"] == "Manager Demo")
    assert client.post("/api/hr/people", json={"name": "=HYPERLINK(1)", "title": "@SUM(A1)", "manager_id": mgr}).status_code == 200
    text = client.get("/api/hr/org/export").content.decode("utf-8-sig")
    line = next(l for l in text.splitlines() if "HYPERLINK" in l)
    assert line.split(",")[1].startswith("'=") and "'@SUM" in line
    p = _preview(client, text)  # an exported file still round-trips: the apostrophe is removed again on import
    assert p["errors"] == [] and sum(p["counts"].values()) == 0


def test_someone_removed_here_but_active_in_the_hr_system_comes_back(client):
    login(client, "hr.demo")
    people = {p["name"]: p for p in client.get("/api/hr/org").json()["people"]}
    assert client.delete(f"/api/hr/people/{people['Development Demo 11']['id']}").status_code == 200
    text = _read("organisation_export_current.csv")  # the HR system still lists them as active
    p = _preview(client, text)
    assert p["errors"] == [] and p["counts"]["rejoin"] == 1
    assert [c["employee_id"] for c in p["changes"] if c["kind"] == "rejoin"] == ["development11.demo"]
    client.post("/api/hr/org/import/apply", json={"csv": text, "file_sha256": p["file_sha256"]})
    assert "Development Demo 11" in {x["name"] for x in client.get("/api/hr/org").json()["people"]}


def test_a_second_top_of_the_organisation_round_trips_through_export_and_import(client):
    """HR sits outside the reporting line (blank manager_id), so an exported file must import again without an error."""
    from app.db import session
    from app.models import User
    with session() as db:
        db.query(User).filter_by(username="hr.demo").one().manager_id = None  # a second person with no manager
        db.commit()
    login(client, "hr.demo")
    text = client.get("/api/hr/org/export").content.decode("utf-8-sig")
    p = _preview(client, text)
    assert p["errors"] == [], p["errors"]
    login(client, "hr.demo")
    # anyone else with a blank manager_id is still refused
    rows = text.splitlines()
    i = next(n for n, r in enumerate(rows) if r.startswith("employee.demo,"))
    cells = rows[i].split(",")
    cells[6] = ""
    rows[i] = ",".join(cells)
    p2 = _preview(client, "\n".join(rows))
    assert any("blank manager_id" in e["message"] for e in p2["errors"])
