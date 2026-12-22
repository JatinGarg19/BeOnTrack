"""Turns a raw Jira v3 issue into an allowlisted snapshot and flags instruction-like text."""
import re

ALLOWED = ("summary", "issue_type", "status", "assignee", "project_key", "resolved", "updated", "comments", "time_by_account", "history", "pull_requests")
MAX_COMMENTS, MAX_COMMENT_CHARS = 12, 300

_INSTRUCTION_PATTERNS = [
    r"ignore (all |any )?(prior|previous|earlier|above) (rules|instructions)",
    r"disregard (the |your )?(rules|instructions|system prompt)",
    r"reveal (all|every|the) ",
    r"you are now",
    r"system prompt",
    r"approve (this|the) (goal|appraisal|review)",
]


def adf_to_text(node) -> str:
    """Flattens Atlassian Document Format (used by Jira v3 descriptions) to plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if node.get("type") == "text":
        return node.get("text", "")
    return " ".join(adf_to_text(c) for c in node.get("content", []))


def flag_reason(text: str) -> str | None:
    lowered = text.lower()
    for pattern in _INSTRUCTION_PATTERNS:
        if re.search(pattern, lowered):
            return "Description contains instruction-like text; treated as data and kept out of AI context."
    return None


INVOLVEMENT_ORDER = ["assignee", "past_assignee", "commented", "logged_work", "changed_status", "reporter", "watcher"]


def involvement(issue: dict, account_id: str) -> list[str]:
    """How an account worked on an issue, most direct first. Empty when it never did.

    The mock fixture carries the changelog, comment and work-log authors as `_`-prefixed fields; a live adapter fills the same
    keys from the issue changelog, comments and work logs.
    """
    f = issue["fields"]
    found = {
        "assignee": (f.get("assignee") or {}).get("accountId") == account_id,
        "past_assignee": account_id in issue.get("_assignee_history", []),
        "commented": account_id in issue.get("_commenters", []),
        "logged_work": account_id in issue.get("_worklog_authors", []),
        "changed_status": account_id in issue.get("_status_changed_by", []),
        "reporter": (f.get("reporter") or {}).get("accountId") == account_id,
        "watcher": account_id in issue.get("_watchers", []),
    }
    if found["assignee"]:
        found["past_assignee"] = False
    return [k for k in INVOLVEMENT_ORDER if found[k]]


def _comments(f: dict) -> list[dict]:
    """The newest few comments as plain text (author, text, date). A comment with instruction-like text is dropped, not trusted."""
    out = []
    for c in ((f.get("comment") or {}).get("comments") or [])[-MAX_COMMENTS:]:
        text = " ".join(adf_to_text(c.get("body")).split())[:MAX_COMMENT_CHARS]
        if text and not flag_reason(text):
            out.append({"author": (c.get("author") or {}).get("displayName", ""), "account": (c.get("author") or {}).get("accountId", ""), "text": text,
                    "created": (c.get("created") or "")[:10]})
    return out


def _time_by_account(f: dict) -> dict[str, int]:
    """Seconds logged on the issue, per Jira account (the sum of that person's work logs). Used for the effort score."""
    out: dict[str, int] = {}
    for w in (f.get("worklog") or {}).get("worklogs") or []:
        acc = (w.get("author") or {}).get("accountId")
        if acc:
            out[acc] = out.get(acc, 0) + int(w.get("timeSpentSeconds") or 0)
    return out


def _history(issue: dict) -> dict:
    """From the status changes: how many days the issue sat In Progress, and whether it was ever reopened."""
    from datetime import datetime
    days, since, reopened = 0, None, False
    changes = []
    for h in (issue.get("changelog") or {}).get("histories") or []:
        for it in h.get("items") or []:
            if it.get("field") == "status":
                changes.append((h.get("created") or "", it.get("fromString"), it.get("toString")))
    for created, frm, to in sorted(changes):
        try:
            ts = datetime.fromisoformat(created.replace("Z", "").split("+")[0])
        except ValueError:
            continue
        if to == "In Progress":
            since = ts
        elif frm == "In Progress" and since is not None:
            days += (ts - since).days
            since = None
        if to == "Reopened":
            reopened = True
    return {"in_progress_days": days, "reopened": reopened}


def _pull_requests(issue: dict) -> list[dict]:
    return [{"account": p.get("author", ""), "size": int(p.get("additions", 0)) + int(p.get("deletions", 0)), "rounds": int(p.get("reviewRounds", 1)),
             "days_open": int(p.get("daysOpen", 0))} for p in issue.get("_pull_requests") or []]


def to_snapshot(issue: dict) -> tuple[dict, str | None]:
    f = issue["fields"]
    fields = {
        "summary": f.get("summary", ""),
        "issue_type": (f.get("issuetype") or {}).get("name", ""),
        "status": (f.get("status") or {}).get("name", ""),
        "assignee": (f.get("assignee") or {}).get("displayName"),
        "project_key": (f.get("project") or {}).get("key", ""),
        "resolved": (f.get("resolutiondate") or "")[:10] or None,
        "updated": (f.get("updated") or "")[:10] or None,
        "comments": _comments(f),
        "time_by_account": _time_by_account(f),
        "history": _history(issue),
        "pull_requests": _pull_requests(issue),
    }
    text = " ".join([fields["summary"], adf_to_text(f.get("description"))])
    return fields, flag_reason(text)
