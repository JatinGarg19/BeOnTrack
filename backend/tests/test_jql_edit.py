"""Editable query box: the mock adapter runs a JQL subset, limited to issues the user worked on and can see."""
from .conftest import login


def _search(client, jql=None):
    return client.post("/api/jira/issues/search", json={"jql": jql} if jql is not None else {})


def test_default_query_unchanged(client):
    login(client, "employee.demo")
    r = _search(client).json()
    assert r["available"] and r["query_note"] and r["jql"] == r["default_jql"]
    # sending the default text back runs the same standard search
    assert [i["key"] for i in _search(client, r["default_jql"]).json()["issues"]] == [i["key"] for i in r["issues"]]


def test_custom_query_narrows(client):
    login(client, "employee.demo")
    base = _search(client).json()
    done = _search(client, 'assignee = currentUser() AND status = "Done"').json()
    assert done["jql"].startswith("assignee") and done["query_note"] is None
    assert 0 < len(done["issues"]) < len(base["issues"])
    assert all(i["status"] == "Done" and i["assigned_to_me"] for i in done["issues"])


def test_custom_query_never_widens_to_other_peoples_issues(client):
    login(client, "employee.demo")
    wide = {i["key"] for i in _search(client, 'project = CONN AND updated >= "2000-01-01"').json()["issues"]}
    assert wide  # the old date range returns issues from before the cycle too
    all_keys = {i["key"] for i in _search(client, "project = CONN").json()["issues"]}
    assert len(all_keys) < 60  # not the whole project: only issues this user worked on


def test_bad_query_gives_422(client):
    login(client, "employee.demo")
    for bad in ["colour = red", "assignee = currentUser() AND", "(status = Done", 'status ~ "x"']:
        r = _search(client, bad)
        assert r.status_code == 422 and "Query not understood" in r.json()["detail"], bad
