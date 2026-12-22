"""The synthetic HR Jira project (HR-1 to HR-12) in the mock fixture: HR people see their own HR work as Jira evidence."""
import os
from datetime import date

from app.jira_adapter.mock_adapter import MockJiraAdapter

FIXTURE = os.path.join(os.path.dirname(__file__), "..", "data", "mock_jira", "conn_issues.json")


def test_hr_project_has_twelve_synthetic_issues():
    issues = [i for i in MockJiraAdapter(FIXTURE)._issues() if i["key"].startswith("HR-")]
    assert sorted(int(i["key"][3:]) for i in issues) == list(range(1, 13))
    assert all(i["fields"]["project"]["key"] == "HR" for i in issues)
    assert {i["fields"]["assignee"]["accountId"] for i in issues} == {"acc-hr-prerna", "acc-hr-mehak"}


def test_hr_people_find_their_hr_work_and_nobody_else_does():
    jira = MockJiraAdapter(FIXTURE)
    prerna = {i["key"] for i in jira.search_candidates("acc-hr-prerna", date(2026, 10, 1))}
    assert {"HR-1", "HR-5", "HR-12"} <= prerna and all(k.startswith("HR-") for k in prerna)  # assigned, plus Mehak's issues she comments on
    assert not any(i["key"].startswith("HR-") for i in jira.search_candidates("acc-employee", date(2026, 10, 1)))
