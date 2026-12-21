"""Reopened Jira issues: work linked to a goal as done that Jira now shows as unresolved again.

A link remembers whether its issue was resolved when it was linked (GoalJiraLink.linked_as_done). When Home loads, the app
re-reads those issues through the Jira adapter, with the goal owner's Jira access, and refreshes their snapshots. An issue
that was done when linked and is unresolved now is "reopened": the owner and their manager both see a notice on Home asking
them to unlink it until it is finished. The notice is computed from the live link, so when either of them unlinks it (or the
issue is resolved again in Jira) it disappears for both.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services
from .jira_adapter.interface import JiraUnavailable, get_adapter
from .models import Goal, GoalJiraLink, JiraIssueSnapshot, User
from .security import Caller


def is_reopened(link: GoalJiraLink, snap: JiraIssueSnapshot) -> bool:
    return bool(link.linked_as_done) and not (snap.fields or {}).get("resolved")


def reopened_links(db: Session, caller: Caller, refresh: bool = True) -> dict:
    """refresh=True re-reads the linked issues from Jira (when Home opens). refresh=False only re-checks the stored links and
    snapshots: no Jira call, so Home can poll it cheaply and drop a notice within seconds of the other person unlinking."""
    cycle = services.current_cycle(db)
    owners = {caller.id, *caller.report_ids}
    rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot, Goal)
                      .join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .join(Goal, GoalJiraLink.goal_id == Goal.id)
                      .where(Goal.owner_id.in_(owners), Goal.cycle_id == cycle.id, GoalJiraLink.linked_as_done.is_(True))
                      .order_by(GoalJiraLink.id)).all()
    if not rows:
        return {"available": True, "items": []}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(owners)))}
    if not refresh:
        return {"available": True, "items": _items(rows, people, caller)}
    try:
        adapter = get_adapter()
        checked: dict[tuple[str, int], bool] = {}
        for link, snap, goal in rows:
            k = (snap.issue_key, goal.owner_id)
            if k in checked:
                continue
            issue = adapter.get_issue(snap.issue_key, people[goal.owner_id].jira_account_id or "")
            if issue is not None:  # None: the owner can no longer see it in Jira; keep the stored snapshot
                services._upsert_snapshot(db, issue)
            checked[k] = True
    except (JiraUnavailable, NotImplementedError):
        return {"available": False, "items": [], "note": "Jira is unavailable, so reopened issues could not be checked."}
    db.commit()
    for _, snap, _ in rows:
        db.refresh(snap)
    return {"available": True, "items": _items(rows, people, caller)}


def _items(rows, people, caller: Caller) -> list[dict]:
    items = []
    for link, snap, goal in rows:
        if not is_reopened(link, snap):
            continue
        owner = people[goal.owner_id]
        items.append({"link_id": link.id, "key": snap.issue_key, "summary": snap.fields.get("summary"), "status": snap.fields.get("status"),
                      "updated": snap.fields.get("updated"), "goal_id": goal.id, "goal_type": goal.category, "goal_title": goal.title,
                      "owner": {"id": owner.id, "name": owner.name}, "mine": owner.id == caller.id,
                      "linked_on": link.created_at.date().isoformat()})
    return items
