"""Mock Jira adapter: serves the synthetic CONN project from the database, or from the JSON fixture.

The issues live in the `mock_jira_issues` table (loaded by db/init/04_sample_jira.sql). When that table is empty, as in tests
or a database set up without the SQL scripts, the adapter reads the JSON fixture the SQL is generated from.
The fixture copies Jira Cloud REST API v3 field names so the cloud adapter can replace this one by configuration.
`_visible_to` and `_watchers` are fixture-only fields that simulate Jira's permission and watcher checks.
"""
import json
from datetime import date

from .interface import JiraUnavailable
from .mapping import involvement


class MockJiraAdapter:
    def __init__(self, path: str):
        self.path = path

    def _issues(self) -> list[dict]:
        from_db = self._issues_from_db()
        if from_db:
            return from_db
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)["issues"]
        except OSError as e:
            raise JiraUnavailable(str(e)) from e

    @staticmethod
    def _issues_from_db() -> list[dict]:
        from sqlalchemy import select
        from sqlalchemy.exc import SQLAlchemyError

        from ..db import session
        from ..models import MockJiraIssue

        try:
            db = session()
        except RuntimeError:  # no database configured (scripts and unit tests that use the adapter alone): use the fixture
            return []
        try:
            return list(db.scalars(select(MockJiraIssue.issue).order_by(MockJiraIssue.position)))
        except SQLAlchemyError:  # table missing (older database before ensure_schema ran): use the fixture
            return []
        finally:
            db.close()

    @staticmethod
    def _can_see(issue: dict, account_id: str) -> bool:
        allowed = issue.get("_visible_to")
        return allowed is None or account_id in allowed

    def search_candidates(self, account_id: str, updated_since: date) -> list[dict]:
        """Issues the account worked on in any way: assigned now or before, commented, logged work, changed status, reported or watched."""
        out = []
        for issue in self._issues():
            f = issue["fields"]
            mine = bool(involvement(issue, account_id))
            if mine and self._can_see(issue, account_id) and f.get("updated", "")[:10] >= updated_since.isoformat():
                out.append(issue)
        return sorted(out, key=lambda i: i["fields"].get("updated", ""), reverse=True)

    def search_jql(self, account_id: str, jql: str) -> list[dict]:
        """Runs an edited query (a JQL subset, see jql.py) over the issues this account worked on and can see."""
        from .jql import run_jql
        return run_jql(self._issues(), jql, account_id, self._can_see)

    def get_issue(self, issue_key: str, account_id: str) -> dict | None:
        for issue in self._issues():
            if issue["key"] == issue_key:
                return issue if self._can_see(issue, account_id) else None
        return None
