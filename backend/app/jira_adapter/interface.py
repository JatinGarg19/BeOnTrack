"""The boundary between BeOnTrack and Jira (blueprint v2.2 section 5).

Both adapters return raw issues in the Jira Cloud REST API v3 shape ({"key", "fields": {...}}).
mapping.py turns them into allowlisted snapshots, so nothing else in the app sees raw Jira JSON.
"""
from datetime import date
from typing import Protocol


class JiraAdapter(Protocol):
    def search_candidates(self, account_id: str, updated_since: date) -> list[dict]:
        """Issues the user is assigned to or watches, updated on or after the date (read-only)."""

    def get_issue(self, issue_key: str, account_id: str) -> dict | None:
        """One issue, or None when it does not exist or the user cannot see it."""


class JiraUnavailable(Exception):
    """Raised when Jira cannot be reached; manual evidence must keep working (eval AP-10)."""


def get_adapter() -> JiraAdapter:
    from ..config import settings

    mode = settings().jira_mode
    if mode == "mock":
        from .mock_adapter import MockJiraAdapter
        return MockJiraAdapter(settings().mock_jira_file)
    if mode == "cloud":
        from .cloud_adapter import CloudJiraAdapter
        return CloudJiraAdapter()
    raise RuntimeError(f"Unknown JIRA_MODE: {mode}")
