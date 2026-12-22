"""Manager approval of the Jira issues an employee linked to their goals.

The employee links an issue (or the app does it from the skill file) and it starts as "not sent": the manager sees nothing until the employee
selects links and sends them for approval, which makes them "pending". The employee's manager can:
- approve it;
- ask for changes, with a comment the employee sees on their screens;
- reject the link (this issue does not belong to this goal), with a reason. A rejected link is not evidence: it stays visible to the employee as
  "Rejected" until they remove it or move it to another goal (which makes it "not sent" again).
Any later change by the employee to the goal or the role puts the link back to "not sent" (to be sent again). Only the direct manager acts here.
Each issue also shows the effort taken (High, Medium or Low, worked out by the effort skill). It is not a weightage.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock, cycles
from .goal_types import NOT_AGREED, link_roles
from .models import Goal, GoalJiraLink, JiraIssueSnapshot, User
from .security import Caller
from .services import current_cycle, effort_levels

DECISIONS = {"approved", "changes_requested", "rejected"}


def _row(link: GoalJiraLink, snap: JiraIssueSnapshot, goal: Goal, score: dict | None = None) -> dict:
    f = snap.fields or {}
    return {"link_id": link.id, "key": snap.issue_key, "summary": f.get("summary", ""), "issue_type": f.get("issue_type"), "status": f.get("status"),
            "resolved": f.get("resolved"), "goal_id": goal.id, "goal_type": goal.category, "goal": goal.success_criteria or goal.title, "goal_weight": goal.weight,
            "contribution_role": link.contribution_role, "contribution_roles": link_roles(link), "contribution_note": link.contribution_note or "", "description": link.work_summary,
            "effort": (score or {}).get("effort"), "effort_basis": (score or {}).get("effort_basis"),
            "approval_status": link.approval_status or "pending", "manager_comment": link.manager_comment,
            "approved_at": link.approved_at.isoformat() if link.approved_at else None, "auto_linked": bool(link.auto_linked),
            "flagged": bool(snap.flagged_reason)}


def list_for_manager(db: Session, caller: Caller) -> dict:
    """Every linked Jira issue on the goals of the caller's direct reports this cycle, grouped by person."""
    if not caller.report_ids:
        raise HTTPException(403, "Managers only")
    cycle = current_cycle(db, caller)
    rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot, Goal, User)
                      .join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .join(Goal, GoalJiraLink.goal_id == Goal.id).join(User, Goal.owner_id == User.id)
                      .where(Goal.owner_id.in_(caller.report_ids), Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.not_in(NOT_AGREED),
                              GoalJiraLink.approval_status != "not_sent")  # only what the employee has sent
                      .order_by(User.name, Goal.id, JiraIssueSnapshot.issue_key)).all()
    people: dict[int, dict] = {}
    scores: dict[int, dict] = {}
    for link, snap, goal, user in rows:
        p = people.setdefault(user.id, {"user_id": user.id, "name": user.name, "title": user.title, "links": [], "pending": 0})
        if user.id not in scores:
            scores[user.id] = effort_levels(db, user, cycles.goal_cycle_ids(db, cycle))
        r = _row(link, snap, goal, scores[user.id].get(link.id))
        p["links"].append(r)
        p["pending"] += r["approval_status"] == "pending" and not r["flagged"]
    people_list = sorted(people.values(), key=lambda p: (-p["pending"], p["name"]))
    return {"pending": sum(p["pending"] for p in people_list), "people": people_list}


def review(db: Session, caller: Caller, link_id: int, decision: str, comment: str | None) -> dict:
    link = db.get(GoalJiraLink, link_id)
    goal = db.get(Goal, link.goal_id) if link else None
    if not link or not goal or goal.owner_id not in caller.report_ids:
        raise HTTPException(404, "Not found")  # not your report's link
    if decision not in DECISIONS:
        raise HTTPException(422, "decision must be approved, changes_requested or rejected")
    snap = db.get(JiraIssueSnapshot, link.snapshot_id)
    if snap.flagged_reason:
        raise HTTPException(409, "This issue is flagged for instruction-like text and cannot be approved.")
    if (link.approval_status or "not_sent") == "not_sent":
        raise HTTPException(409, "The employee has not sent this issue for approval yet.")
    comment = (comment or "").strip()[:500] or None
    if decision in ("changes_requested", "rejected") and (not comment or len(comment) < 3):
        raise HTTPException(422, "Say what should change, so the employee knows what to fix." if decision == "changes_requested"
                            else "Give a reason for rejecting this link, so the employee knows why.")
    link.approval_status, link.manager_comment = decision, comment
    link.approved_by, link.approved_at = caller.id, clock.now()
    audit.record(db, caller.id, "goal.jira_link_review", "goal", goal.id, link_id=link.id, issue_key=snap.issue_key, decision=decision, owner_id=goal.owner_id)
    db.commit()
    owner = db.get(User, goal.owner_id)
    return _row(link, snap, goal, effort_levels(db, owner, cycles.goal_cycle_ids(db, current_cycle(db, caller))).get(link.id))
