"""The yearly view rolls up the quarters inside the year, so it shows the same goals, links and evidence instead of nothing."""
from .conftest import login


def _apply(client, code):
    r = client.post("/api/hr/cycle/apply", json={"code": code, "scope": "all"})
    assert r.status_code == 200, r.text


def test_yearly_view_shows_the_quarters_data(client):
    login(client, "employee.demo")
    quarter = client.get("/api/goals").json()
    quarter_links = {i["key"]: i["link_id"] for i in client.post("/api/jira/issues/search", json={}).json()["issues"] if i["link_id"]}
    assert quarter and quarter_links

    login(client, "hr.demo")
    _apply(client, "FY-2026")

    login(client, "employee.demo")
    year = client.get("/api/goals").json()
    assert {g["id"] for g in year} == {g["id"] for g in quarter}                    # the year contains the quarter's goals
    year_links = {i["key"]: i["link_id"] for i in client.post("/api/jira/issues/search", json={}).json()["issues"] if i["link_id"]}
    assert year_links == quarter_links
    ev = client.get(f"/api/goals/{year[0]['id']}/evidence").json()
    assert ev["goal"]["id"] == year[0]["id"]
    assert client.get("/api/appraisals/work-items").json()["items"]                  # the self-appraisal tree has its issues too


def test_the_manager_sees_the_team_in_the_yearly_view(client):
    login(client, "hr.demo")
    _apply(client, "FY-2026")
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == "Employee Demo")
    assert client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"]
    assert any(p["links"] for p in client.get("/api/manager/jira-links").json()["people"])
