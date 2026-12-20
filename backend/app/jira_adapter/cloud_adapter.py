"""Jira Cloud adapter: a stub for the hackathon (blueprint v2.2 sections 5.1, 5.2 and 5.7).

Production design: OAuth 2.0 (3LO), read-only scope, POST https://api.atlassian.com/ex/jira/{cloudId}/rest/api/3/search/jql
with an allowlisted `fields` list, pagination and rate-limit handling. Never connect the company's Jira during the event.
"""
from datetime import date


class CloudJiraAdapter:
    def search_candidates(self, account_id: str, updated_since: date) -> list[dict]:
        raise NotImplementedError("Jira Cloud adapter is post-hackathon work. Set JIRA_MODE=mock.")

    def get_issue(self, issue_key: str, account_id: str) -> dict | None:
        raise NotImplementedError("Jira Cloud adapter is post-hackathon work. Set JIRA_MODE=mock.")
