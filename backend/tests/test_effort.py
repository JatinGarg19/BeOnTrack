"""Effort required (High / Medium / Low) follows the effort skill: work logs first, else the person's comments, with the
needs-more-info rule, corrected by history and pull requests. Hours are worked out inside and never shown."""
from app.effort import estimate_hours, level

ME, OTHER = "acc-me", "acc-other"


def c(account, text):
    return {"account": account, "author": account, "text": text, "created": "2026-12-01"}


def test_work_logs_come_first_and_set_the_level():
    for hours, want in ((1, "low"), (3, "medium"), (7, "high")):
        h, basis = estimate_hours({"time_by_account": {ME: hours * 3600, OTHER: 40 * 3600}, "comments": [c(ME, "Fixed it and merged the PR")]}, ME)
        assert h == hours and level(h) == want and basis == "Jira work logs"     # a colleague's time and the comments are ignored


def test_without_a_work_log_the_first_and_last_comment_say_what_kind_of_work_it_was():
    code = [c(ME, "Picked this up and reproduced it locally."), c(ME, "Fixed in the retry logic and added tests; the pull request is merged.")]
    assert estimate_hours({"comments": code}, ME) == (4.0, "your comments show a code fix") and level(4.0) == "medium"
    config = [c(ME, "Looked at the settings."), c(ME, "Changed the timeout property in the connector config; verified.")]
    h, basis = estimate_hours({"comments": config}, ME)
    assert h == 1.5 and level(h) == "low" and "config fix" in basis
    only_check = [c(ME, "Reviewed the change and checked it against the pilot logs. Looks good.")]
    assert estimate_hours({"comments": only_check}, ME)[0] == 1.0


def test_no_time_counts_while_an_issue_waits_for_more_information():
    asked = [c(ME, "Taking this one."), c(ME, "I need more info: which environment does this happen in?")]
    assert estimate_hours({"comments": asked}, ME) == (0.0, "waiting for more information")
    # a colleague replies and the person then does the work: only the work after the reply counts
    answered = asked + [c(OTHER, "It only happens on the pilot site."), c(ME, "Thanks. Fixed with a small code patch and merged.")]
    h, basis = estimate_hours({"comments": answered}, ME)
    assert h == 4.0 and "code fix" in basis
    # information arrived but no work yet: just the baseline
    assert estimate_hours({"comments": asked + [c(OTHER, "Logs attached.")]}, ME)[0] == 0.5


def test_pull_requests_and_history_correct_a_comment_based_estimate():
    base = [c(ME, "Picked this up."), c(ME, "Fixed the handler and merged the change.")]
    big_pr = {"comments": base, "pull_requests": [{"account": ME, "size": 600, "rounds": 3, "days_open": 6}]}
    h, basis = estimate_hours(big_pr, ME)
    assert h == 4.0 + 3.0 + 1.0 and level(h) == "high" and "pull request" in basis
    slow = {"comments": base, "history": {"in_progress_days": 6, "reopened": True}}
    assert estimate_hours(slow, ME)[0] == 4.0 + 1.0 + 1.5
    assert estimate_hours({"comments": base, "pull_requests": [{"account": OTHER, "size": 900, "rounds": 4, "days_open": 9}]}, ME)[0] == 4.0   # someone else's PR
    waiting = {"comments": [c(ME, "Need more info please.")], "pull_requests": [{"account": ME, "size": 900, "rounds": 4, "days_open": 9}]}
    assert estimate_hours(waiting, ME)[0] == 0.0                                                         # nothing is added while waiting


def test_no_evidence_counts_half_an_hour():
    assert estimate_hours({}, ME) == (0.5, "no work log or comment") and level(0.5) == "low"
    assert estimate_hours({"comments": [c(OTHER, "Thanks for picking this up.")]}, ME)[0] == 0.5


def test_screens_get_only_a_level_never_hours_or_a_score(client):
    from .conftest import login
    login(client, "employee.demo")
    issues = client.post("/api/jira/issues/search", json={}).json()["issues"]
    linked = [i for i in issues if i["link_id"]]
    assert linked and all(i["effort"] in ("low", "medium", "high") and i["effort_basis"] for i in linked)
    for i in issues:
        for hidden in ("hours", "score", "time_by_account", "comments", "history", "pull_requests"):
            assert hidden not in i
    goal_id = linked[0]["linked_goal_id"]
    rows = client.get(f"/api/goals/{goal_id}/evidence").json()["jira"]
    assert rows and all(r["effort"] in ("low", "medium", "high") and "hours" not in r and "score" not in r for r in rows)
    login(client, "manager.demo")
    people = client.get("/api/manager/jira-links").json()["people"]
    assert all("hours" not in l and "score" not in l and l["effort"] in ("low", "medium", "high") for p in people for l in p["links"])
