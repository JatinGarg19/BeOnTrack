"""Reopened Jira issues: work linked to a goal as done that Jira now shows as unresolved again.

A link remembers whether its issue was resolved when it was linked (GoalJiraLink.linked_as_done). When Home loads, the app
re-reads those issues through the Jira adapter, with the goal owner's Jira access, and refreshes their snapshots. An issue
that was done when linked and is unresolved now is "reopened": the owner and their manager both see a notice on Home asking
them to unlink it until it is finished. The notice is computed from the live link, so when either of them unlinks it (or the
issue is resolved again in Jira) it disappears for both.
"""
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import cycles, services
from .jira_adapter.interface import JiraUnavailable, get_adapter
from .jira_adapter.mapping import to_snapshot
from datetime import timedelta

from . import clock
from .models import AuditLog, Goal, GoalJiraLink, JiraIssueSnapshot, User
from .security import Caller


def is_reopened(link: GoalJiraLink, snap: JiraIssueSnapshot) -> bool:
    return bool(link.linked_as_done) and not (snap.fields or {}).get("resolved")


def reopened_links(db: Session, caller: Caller, refresh: bool = True) -> dict:
    """refresh=True re-reads the linked issues from Jira (when Home opens). refresh=False only re-checks the stored links and
    snapshots: no Jira call, so Home can poll it cheaply and drop a notice within seconds of the other person unlinking."""
    cycle = services.current_cycle(db, caller)
    owners = {caller.id, *caller.report_ids}
    rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot, Goal)
                      .join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .join(Goal, GoalJiraLink.goal_id == Goal.id)
                      .where(Goal.owner_id.in_(owners), Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", GoalJiraLink.linked_as_done.is_(True))
                      .order_by(GoalJiraLink.id)).all()
    if not rows:
        return {"available": True, "items": [], "cleared": _recently_cleared(db, caller, owners)}
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(owners)))}
    if not refresh:
        return {"available": True, "items": _items(rows, people, caller), "cleared": _recently_cleared(db, caller, owners)}
    try:
        adapter = get_adapter()
        checked: dict[tuple[str, int], bool] = {}
        for link, snap, goal in rows:
            k = (snap.issue_key, goal.owner_id)
            if k in checked:
                continue
            issue = adapter.get_issue(snap.issue_key, people[goal.owner_id].jira_account_id or "")
            checked[k] = True
            if issue is None:  # the owner can no longer see it in Jira; keep the stored snapshot
                continue
            fields, flagged = to_snapshot(issue)
            if fields == snap.fields and flagged == snap.flagged_reason:
                continue  # unchanged: no write, so no lock taken
            # Write and commit one snapshot at a time. Home also refreshes snapshots (the Jira candidate search) in parallel;
            # holding at most one row lock at a time means the two can never deadlock each other.
            try:
                snap.fields, snap.flagged_reason, snap.fetched_at = fields, flagged, clock.now()
                db.commit()
            except OperationalError:
                db.rollback()  # a busy row: keep the stored snapshot; the next check picks the change up
    except (JiraUnavailable, NotImplementedError):
        return {"available": False, "items": [], "note": "Jira is unavailable, so reopened issues could not be checked."}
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


def _recently_cleared(db: Session, caller: Caller, owners: set[int]) -> list[dict]:
    """Reopened links unlinked in the last 15 minutes on goals in the caller's scope, with who actually unlinked them (from the
    audit log). Home uses this to say "Priya unlinked CONN-115" instead of guessing who it was."""
    since = clock.now() - timedelta(minutes=15)
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "goal.jira_unlink", AuditLog.created_at >= since)
                      .order_by(AuditLog.id.desc()).limit(200)).all()
    out = []
    for a in rows:
        d = a.detail or {}
        if d.get("reason") != "reopened" or d.get("owner_id") not in owners:
            continue
        actor = db.get(User, a.actor_id)
        out.append({"link_id": d.get("link_id"), "key": d.get("issue_key"), "by": {"id": actor.id, "name": actor.name} if actor else None,
                    "by_me": a.actor_id == caller.id, "owner_is_me": d.get("owner_id") == caller.id})
    return out
