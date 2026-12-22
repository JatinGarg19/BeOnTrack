"""Business logic shared by the REST API and the MCP server. Every function takes the caller and enforces scope."""
import json
import threading
import re
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, clock, cycles, effort
from .ai import coach as coach_ai
from .ai import appraisal_agent, goal_suggest, self_appraisal
from .ai.nudge import NudgeFailed
from .ai.guards import RATING_DECLINE, check_input, is_rating_request
from .ai.provider import ModelRefused, ModelUnavailable, Provider
from .config import settings
from .jira_adapter.interface import JiraUnavailable, get_adapter
from .jira_adapter.mapping import involvement, to_snapshot
from .models import (AppraisalClaim, AuditLog, Department, Goal, GoalJiraLink, GoalProgress, GoalTypeRow, JiraAutoLinkSkip, JiraIssueSnapshot, LearningCards,
                     LearningPlan, LearningPractice, LearningQuiz, ManagerReview, ReviewCycle, SelfAppraisal, User)
from . import progress
from .goal_types import CONTRIBUTION_ROLES, CUSTOMER_ISSUE_TYPES, CUSTOMER_SUCCESS, GOAL_TYPES, NOT_AGREED, link_roles, roles_of
from .progress import metric_out
from .security import Caller, is_leadership, own_goal, visible_appraisal, visible_goal

ROLES = {"owner", "implementer", "reviewer", "investigator", "coordinator", "mentor"}  # the older single roles, still accepted


def _pick_roles(role: str | None, roles: list[str] | None) -> tuple[str, list[str]]:
    """(the value kept in contribution_role, the work types). Several work types can be chosen; an older single role is still accepted."""
    if roles:
        clean = list(dict.fromkeys(r for r in roles))
        bad = [r for r in clean if r not in CONTRIBUTION_ROLES]
        if bad or len(clean) > len(CONTRIBUTION_ROLES):
            raise HTTPException(422, f"contribution_roles must be from: {', '.join(CONTRIBUTION_ROLES)}")
        return clean[0], clean
    if role in ROLES or role in CONTRIBUTION_ROLES:
        return role, roles_of(None, role)
    raise HTTPException(422, "Choose at least one kind of work you did on this issue")

MIN_COHORT = 5


def current_cycle(db: Session, caller: Caller | None = None) -> ReviewCycle:
    """The cycle this person works on: their own HR choice, else HR's choice for everyone, else the open quarter (cycles.py)."""
    return cycles.active_cycle(db, caller.id if caller else None)


def change_stamp(db: Session, caller: Caller) -> str:
    """A short fingerprint of everything on the caller's screens that the other side can change: their own goals and links, their team's
    goals, links, deletion requests and appraisals (managers), and unread reminders. The screens ask for it every few seconds and
    reload only when it differs, so a manager's decision shows up almost at once without reloading everything on a timer."""
    import hashlib

    def mine(owner_ids):
        links = db.execute(select(func.count(), func.max(GoalJiraLink.approved_at), func.sum(case((GoalJiraLink.approval_status == "approved", 1), else_=0)),
                                  func.sum(case((GoalJiraLink.approval_status == "changes_requested", 1), else_=0)), func.max(GoalJiraLink.id),
                                  func.sum(case((GoalJiraLink.approval_status == "rejected", 1), else_=0)))
                           .join(Goal, Goal.id == GoalJiraLink.goal_id).where(Goal.owner_id.in_(owner_ids))).one()
        goals = db.execute(select(func.count(), func.sum(Goal.weight), func.max(Goal.modified_at), func.sum(case((Goal.awaiting == "employee", 1), else_=0)),
                                  func.sum(case((Goal.delete_requested_by.is_not(None), 1), else_=0)), func.max(Goal.delete_requested_at),
                                  func.sum(case((Goal.status.in_(NOT_AGREED), 1), else_=0)), func.sum(case((Goal.status == "rejected", 1), else_=0)), func.sum(case((Goal.change_requested_at.is_not(None), 1), else_=0)), func.max(Goal.change_response), func.sum(case((Goal.modified_ack.is_(True), 1), else_=0)),
                                  func.max(Goal.id)).where(Goal.owner_id.in_(owner_ids))).one()
        aps = db.execute(select(func.count(), func.sum(case((SelfAppraisal.status == "submitted", 1), else_=0)))
                         .where(SelfAppraisal.employee_id.in_(owner_ids))).one()
        return tuple(links), tuple(goals), tuple(aps)

    parts = [mine([caller.id])]
    if caller.report_ids:
        parts.append(mine(list(caller.report_ids)))
    from . import reminders as reminders_mod  # imported here: reminders imports this module
    parts.append(reminders_mod.unread_count(db, caller))
    return hashlib.md5(repr(parts).encode()).hexdigest()[:12]


def me(caller: Caller, db: Session | None = None) -> dict:
    u = caller.user
    caps = ["employee"] + (["manager"] if caller.is_manager else []) + (["hr"] if u.is_hr else []) + (["executive"] if u.is_executive else [])
    dept = db.get(Department, u.department_id).name if db is not None and u.department_id else None
    return {"id": u.id, "username": u.username, "name": u.name, "department": dept, "title": u.title, "photo": u.photo, "capabilities": caps,
            "goals_optional": bool(u.is_executive)}


# ---------------- goals and evidence ----------------

_PRIVATE_FIELDS = {"time_by_account", "comments", "history", "pull_requests"}  # inputs to the effort level; not sent to the screens

# How much effort the person put into each linked Jira issue, as High / Medium / Low (never hours or a score). It follows the effort skill,
# backend/data/skills/effort/SKILL.md, and is implemented in effort.py. It has nothing to do with weightage.
def effort_levels(db: Session, owner: User, cycle_ids: list[int]) -> dict[int, dict]:
    """{link id: {"effort": "low|medium|high", "effort_basis": why}} for every Jira link on the owner's goals in these cycles."""
    rows = db.execute(select(GoalJiraLink.id, JiraIssueSnapshot.fields, GoalJiraLink.contribution_role, GoalJiraLink.contribution_roles).join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .join(Goal, Goal.id == GoalJiraLink.goal_id).where(Goal.owner_id == owner.id, Goal.cycle_id.in_(cycle_ids))).all()
    return {lid: effort.effort_level(f, owner.jira_account_id, [x for x in (rs or []) if x in CONTRIBUTION_ROLES]) for lid, f, r, rs in rows}


def _goal_out(db: Session, goal: Goal) -> dict:
    snaps = db.scalars(select(JiraIssueSnapshot).join(GoalJiraLink, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                       .where(GoalJiraLink.goal_id == goal.id)).all()
    jira = len(snaps)
    approved = db.scalar(select(func.count()).select_from(GoalJiraLink).where(GoalJiraLink.goal_id == goal.id, GoalJiraLink.approval_status == "approved")) or 0
    done = sum(1 for s in snaps if (s.fields or {}).get("resolved"))  # resolved in Jira = done; the rest are in progress
    coverage = "gap" if (jira == 0 or goal.status == "at_risk") else "covered"  # evidence coverage, never a score
    return {"id": goal.id, "title": goal.title, "category": goal.category, "weight": goal.weight, "status": goal.status,
            "success_criteria": goal.success_criteria, "linked_jira": jira, "linked_jira_done": done, "linked_jira_approved": approved,
            "coverage": coverage, "metric": metric_out(goal), "weightage_limit": MAX_TOTAL_WEIGHTAGE,
            "awaiting": goal.awaiting or "manager", "recommended_weight": goal.recommended_weight, "manager_reason": goal.manager_reason,
            "change_request": _change_request_out(goal), "change_declined": goal.change_response if not goal.change_requested_at else None,
            "delete_request": _delete_request_out(db, goal), "delete_declined": goal.delete_response if not goal.delete_requested_by else None,
            "manager_change": ({"from": goal.modified_from, "to": goal.weight, "reason": goal.modified_reason, "at": goal.modified_at.isoformat()}
                               if goal.modified_at and not goal.modified_ack else None)}


def _ensure_goals(db: Session, caller: Caller) -> None:
    """Brings the goals in line with the person's goal sheet (see goal_plan.sync_goals) before a screen reads them."""
    from . import goal_plan
    goal_plan.ensure_goals(db, caller)


def list_my_goals(db: Session, caller: Caller) -> list[dict]:
    cycle = current_cycle(db, caller)
    _ensure_goals(db, caller)
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed").order_by(Goal.id)).all()
    return [_goal_out(db, g) for g in goals]


def goal_types(db: Session) -> list[dict]:
    """Active goal types from the master table, in display order (falls back to the defaults if the table is empty)."""
    rows = db.scalars(select(GoalTypeRow).where(GoalTypeRow.is_active.is_(True)).order_by(GoalTypeRow.sort_order)).all()
    return [{"key": r.key, "label": r.label, "hint": r.hint} for r in rows] or GOAL_TYPES


MAX_TOTAL_WEIGHTAGE = 80  # the weightages of all of a person's goals (every goal type together) in one cycle add up to at most this


def _check_goal_weightage(db: Session, owner_id: int, cycle_id: int, new_weight: int, old_weight: int = 0, exclude_goal_id: int | None = None) -> None:
    """Refuses a weightage that would take the person's total over 80. Lowering a weightage is always allowed, so goals set before this
    limit existed can still be brought down step by step."""
    q = select(func.coalesce(func.sum(Goal.weight), 0)).where(Goal.owner_id == owner_id, Goal.cycle_id == cycle_id, Goal.status.not_in(("closed", "rejected")))
    if exclude_goal_id is not None:
        q = q.where(Goal.id != exclude_goal_id)
    others = int(db.scalar(q) or 0)
    if new_weight > old_weight and others + new_weight > MAX_TOTAL_WEIGHTAGE:
        room = max(MAX_TOTAL_WEIGHTAGE - others, 0)
        raise HTTPException(422, f"The total weightage across all goal types can be at most {MAX_TOTAL_WEIGHTAGE}. {others} is already used, "
                                 f"so at most {room} is left for this goal.")


def create_goal(db: Session, caller: Caller, title: str, category: str, success_criteria: str, weight: int,
                metric: dict | None = None) -> dict:
    """The employee proposes a goal under one of the four types. It stays a draft until the manager agrees it."""
    cycle = current_cycle(db, caller)
    cycles.require_open(cycle)
    title = check_input((title or "").strip())
    if not 5 <= len(title) <= 200:
        raise HTTPException(422, "Give the goal a title of 5 to 200 characters")
    labels = [t["label"] for t in goal_types(db)]
    if category not in labels:
        raise HTTPException(422, f"Goal type must be one of: {', '.join(labels)}")
    if not 0 <= weight <= 100:
        raise HTTPException(422, "Weight must be between 0 and 100")
    _check_goal_weightage(db, caller.id, cycle.id, weight)
    criteria = check_input(success_criteria.strip()) if success_criteria and success_criteria.strip() else ""
    # Someone with no manager (the top of the organisation) has nobody to agree a goal, so it counts as agreed at once.
    g = Goal(cycle_id=cycle.id, owner_id=caller.id, manager_id=caller.user.manager_id, title=title, category=category,
             success_criteria=criteria, weight=weight, status="draft" if caller.user.manager_id else "active")
    db.add(g)
    db.flush()
    audit.record(db, caller.id, "goal.create", "goal", g.id, title=title, type=category, weight=weight)
    db.commit()
    if metric and (metric.get("label") or "").strip():
        progress.set_target(db, caller, g.id, metric.get("label"), metric.get("unit") or "", metric.get("start"), metric.get("target"))
    db.refresh(g)
    return _goal_out(db, g)


def remove_draft_goal(db: Session, caller: Caller, goal_id: int) -> None:
    """The owner withdraws a goal the manager has not agreed yet. Agreed goals are never deleted here."""
    goal = own_goal(db, caller, goal_id)
    cycles.require_open_id(db, goal.cycle_id)
    if goal.status not in NOT_AGREED:
        raise HTTPException(409, "Only a draft goal can be removed. Ask your manager to close an agreed goal.")
    has_links = db.scalar(select(func.count()).select_from(GoalJiraLink).where(GoalJiraLink.goal_id == goal.id))
    if has_links:
        raise HTTPException(409, "This draft already has evidence linked; unlink it first.")
    db.query(GoalProgress).filter(GoalProgress.goal_id == goal.id).delete()
    # The owner's own Learning guide material for this goal goes with it; it is never shared or used in appraisals.
    for model in (LearningPlan, LearningQuiz, LearningCards, LearningPractice):
        db.query(model).filter(model.goal_id == goal.id).delete()
    audit.record(db, caller.id, "goal.remove_draft", "goal", goal.id, title=goal.title)
    db.delete(goal)
    db.commit()


def _change_request_out(goal: Goal) -> dict | None:
    if not goal.change_requested_at:
        return None
    return {"title": goal.change_title, "success_criteria": goal.change_criteria, "weight": goal.change_weight, "reason": goal.change_reason,
            "at": goal.change_requested_at.isoformat()}


def _clean_goal_fields(db: Session, goal: Goal, title: str | None, criteria: str | None, weight: int | None) -> tuple[str | None, str | None, int | None]:
    """Validates the fields an employee wants to change and returns only the ones that really differ from the goal."""
    new_title = new_criteria = new_weight = None
    if title is not None and title.strip() != goal.title:
        t = check_input(title.strip()) if title.strip() else ""
        if not 5 <= len(t) <= 200:
            raise HTTPException(422, "Give the goal a title of 5 to 200 characters")
        new_title = t
    if criteria is not None and criteria.strip() != (goal.success_criteria or ""):
        new_criteria = check_input(criteria.strip())[:500] if criteria.strip() else ""
    if weight is not None and weight != goal.weight:
        if not 0 <= weight <= 100:
            raise HTTPException(422, "Weight must be between 0 and 100")
        _check_goal_weightage(db, goal.owner_id, goal.cycle_id, weight, old_weight=goal.weight, exclude_goal_id=goal.id)
        new_weight = weight
    return new_title, new_criteria, new_weight


def edit_goal(db: Session, caller: Caller, goal_id: int, title: str | None, criteria: str | None, weight: int | None, reason: str | None) -> dict:
    """The employee changes their goal. A goal nobody has agreed yet changes at once. An agreed goal does not change until the manager
    approves: the employee's change waits as a request (with a reason) and the goal stays as it is."""
    goal = own_goal(db, caller, goal_id)
    cycles.require_open_id(db, goal.cycle_id)
    if goal.status == "rejected":
        raise HTTPException(409, "This goal was rejected. Delete it or propose a new one.")
    try:
        new_title, new_criteria, new_weight = _clean_goal_fields(db, goal, title, criteria, weight)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if new_title is None and new_criteria is None and new_weight is None:
        raise HTTPException(409, "Nothing to change")
    if goal.status in NOT_AGREED:  # not agreed yet: no approval needed
        if new_title is not None:
            goal.title = new_title
        if new_criteria is not None:
            goal.success_criteria = new_criteria
        if new_weight is not None:
            goal.weight = new_weight
            if (goal.awaiting or "manager") == "employee":  # it was sent back with a recommendation: this is the employee's answer
                goal.awaiting, goal.recommended_weight = "manager", None
        audit.record(db, caller.id, "goal.edit", "goal", goal.id, title=goal.title, changed=[k for k, v in (("title", new_title), ("description", new_criteria), ("weightage", new_weight)) if v is not None])
        db.commit()
        return {**_goal_out(db, goal), "needs_approval": False}
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Give a reason: your manager has to approve a change to an agreed goal")
    if goal.change_requested_at:
        raise HTTPException(409, "A change to this goal is already waiting for your manager")
    goal.change_title, goal.change_criteria, goal.change_weight = new_title, new_criteria, new_weight
    goal.change_reason, goal.change_requested_at, goal.change_response = check_input(reason)[:300], clock.now(), None
    audit.record(db, caller.id, "goal.change_request", "goal", goal.id, title=goal.title, reason=goal.change_reason, new_title=new_title,
                 new_description=new_criteria, new_weight=new_weight, old_weight=goal.weight)
    db.commit()
    return {**_goal_out(db, goal), "needs_approval": True}


def _clear_change(goal: Goal) -> None:
    goal.change_title = goal.change_criteria = goal.change_weight = goal.change_reason = goal.change_requested_at = None


def decide_goal_change(db: Session, caller: Caller, goal_id: int, approve: bool, comment: str | None) -> dict:
    """The manager approves (the change is applied) or declines (with a comment) the employee's change to an agreed goal."""
    goal = visible_goal(db, caller, goal_id)
    if goal.owner_id not in caller.report_ids:
        raise HTTPException(403, "Only the employee's manager can decide this")
    if not goal.change_requested_at:
        raise HTTPException(409, "No change is waiting")
    comment = (comment or "").strip()[:300] or None
    if approve:
        cycles.require_open_id(db, goal.cycle_id)
        if goal.change_weight is not None:  # the totals may have moved since the request was made
            _check_goal_weightage(db, goal.owner_id, goal.cycle_id, goal.change_weight, old_weight=goal.weight, exclude_goal_id=goal.id)
        before = {"title": goal.title, "description": goal.success_criteria, "weight": goal.weight}
        if goal.change_title is not None:
            goal.title = goal.change_title
        if goal.change_criteria is not None:
            goal.success_criteria = goal.change_criteria
        if goal.change_weight is not None:
            goal.weight = goal.change_weight
        audit.record(db, caller.id, "goal.change_approve", "goal", goal.id, title=goal.title, owner_id=goal.owner_id, before=before, comment=comment)
        _clear_change(goal)
        goal.change_response = None
        db.commit()
        return _goal_out(db, goal)
    if not comment or len(comment) < 3:
        raise HTTPException(422, "Say why you are declining, so the employee knows")
    _clear_change(goal)
    goal.change_response = comment
    audit.record(db, caller.id, "goal.change_decline", "goal", goal.id, title=goal.title, owner_id=goal.owner_id, comment=comment)
    db.commit()
    return _goal_out(db, goal)


def withdraw_goal_change(db: Session, caller: Caller, goal_id: int) -> dict:
    goal = own_goal(db, caller, goal_id)
    if not goal.change_requested_at:
        raise HTTPException(409, "No change is waiting")
    _clear_change(goal)
    audit.record(db, caller.id, "goal.change_withdraw", "goal", goal.id, title=goal.title)
    db.commit()
    return _goal_out(db, goal)


def _delete_request_out(db: Session, goal: Goal) -> dict | None:
    if not goal.delete_requested_by:
        return None
    who = db.get(User, goal.delete_requested_by)
    return {"by": "employee" if goal.delete_requested_by == goal.owner_id else "manager", "by_name": who.name if who else "",
            "reason": goal.delete_reason, "at": goal.delete_requested_at.isoformat() if goal.delete_requested_at else None}


def _remove_goal_rows(db: Session, goal: Goal) -> None:
    """Deletes the goal and what hangs off it. A goal that is part of a submitted self-appraisal cannot go: that record is locked."""
    locked = db.scalar(select(func.count()).select_from(AppraisalClaim).join(SelfAppraisal, SelfAppraisal.id == AppraisalClaim.appraisal_id)
                       .where(AppraisalClaim.goal_id == goal.id, SelfAppraisal.status == "submitted")) or 0
    if locked:
        raise HTTPException(409, "This goal is part of a submitted self-appraisal, so it cannot be deleted.")
    db.query(AppraisalClaim).filter(AppraisalClaim.goal_id == goal.id).delete()
    db.query(GoalJiraLink).filter(GoalJiraLink.goal_id == goal.id).delete()
    db.query(GoalProgress).filter(GoalProgress.goal_id == goal.id).delete()
    for model in (LearningPlan, LearningQuiz, LearningCards, LearningPractice):
        db.query(model).filter(model.goal_id == goal.id).delete()
    db.delete(goal)


def request_goal_deletion(db: Session, caller: Caller, goal_id: int, reason: str) -> dict:
    """The employee asks their manager to delete a goal, or the manager asks the employee. Nothing is deleted until the other side agrees."""
    goal = visible_goal(db, caller, goal_id)
    is_owner, is_manager = goal.owner_id == caller.id, goal.owner_id in caller.report_ids
    if is_manager:
        raise HTTPException(403, "Only the employee can delete a goal. As the manager you can reject a proposed goal.")
    if not is_owner:
        raise HTTPException(403, "Only the goal's owner can ask to delete it")
    cycles.require_open_id(db, goal.cycle_id)
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Give a reason for deleting this goal")
    try:
        reason = check_input(reason)[:300]
    except ValueError as e:
        raise HTTPException(422, str(e))
    if goal.delete_requested_by:
        raise HTTPException(409, "A deletion request is already waiting for an answer")
    goal.delete_requested_by, goal.delete_reason, goal.delete_requested_at, goal.delete_response = caller.id, reason, clock.now(), None
    audit.record(db, caller.id, "goal.delete_request", "goal", goal.id, title=goal.title, by="employee" if is_owner else "manager", reason=reason,
                 owner_id=goal.owner_id)
    db.commit()
    return _goal_out(db, goal)


def decide_goal_deletion(db: Session, caller: Caller, goal_id: int, approve: bool, comment: str | None) -> dict:
    """The other side answers a deletion request: approve (the goal and its evidence are deleted) or decline (with a comment)."""
    goal = visible_goal(db, caller, goal_id)
    if not goal.delete_requested_by:
        raise HTTPException(409, "No deletion request is waiting")
    asked_by_owner = goal.delete_requested_by == goal.owner_id
    may_decide = (goal.owner_id in caller.report_ids) if asked_by_owner else (goal.owner_id == caller.id)
    if not may_decide:
        raise HTTPException(403, "The other side decides: the manager answers the employee's request, and the employee answers the manager's")
    comment = (comment or "").strip()[:300] or None
    if approve:
        cycles.require_open_id(db, goal.cycle_id)
        title, gid = goal.title, goal.id
        _remove_goal_rows(db, goal)
        audit.record(db, caller.id, "goal.delete_approve", "goal", gid, title=title, owner_id=goal.owner_id, comment=comment)
        db.commit()
        return {"deleted": gid}
    if not comment or len(comment) < 3:
        raise HTTPException(422, "Say why you are declining, so the other side knows")
    goal.delete_requested_by, goal.delete_reason, goal.delete_requested_at, goal.delete_response = None, None, None, comment
    audit.record(db, caller.id, "goal.delete_decline", "goal", goal.id, title=goal.title, comment=comment, owner_id=goal.owner_id)
    db.commit()
    return _goal_out(db, goal)


def withdraw_goal_deletion(db: Session, caller: Caller, goal_id: int) -> dict:
    goal = visible_goal(db, caller, goal_id)
    if goal.delete_requested_by != caller.id:
        raise HTTPException(409, "You have no deletion request on this goal to withdraw")
    goal.delete_requested_by, goal.delete_reason, goal.delete_requested_at = None, None, None
    audit.record(db, caller.id, "goal.delete_withdraw", "goal", goal.id, title=goal.title)
    db.commit()
    return _goal_out(db, goal)


def modify_weightage(db: Session, caller: Caller, goal_id: int, weight: int, reason: str) -> dict:
    """The manager changes the weightage of a direct report's goal. A reason is required and is kept in the audit log."""
    goal = visible_goal(db, caller, goal_id)
    if goal.owner_id not in caller.report_ids:
        raise HTTPException(403, "Only the employee's manager can modify a goal's weightage")
    if weight < 5 or weight > MAX_TOTAL_WEIGHTAGE or weight % 5:
        raise HTTPException(422, f"Weightage must be a multiple of 5, from 5 to {MAX_TOTAL_WEIGHTAGE} (not 0)")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Give a reason for the change")
    try:
        reason = check_input(reason)[:300]
    except ValueError as e:
        raise HTTPException(422, str(e))
    if goal.status == "rejected":
        raise HTTPException(409, "This goal was rejected, so its weightage cannot be changed")
    if db.scalar(select(SelfAppraisal.id).where(SelfAppraisal.employee_id == goal.owner_id, SelfAppraisal.cycle_id == goal.cycle_id, SelfAppraisal.status == "submitted")) is not None:
        raise HTTPException(409, "This person has submitted their self-appraisal, so the weightage of their goals can no longer be changed")
    if weight == goal.weight:
        raise HTTPException(409, "That is already the weightage")
    _check_goal_weightage(db, goal.owner_id, goal.cycle_id, weight, old_weight=goal.weight, exclude_goal_id=goal.id)
    if goal.status in NOT_AGREED:  # a proposed goal goes back to the employee with the recommendation; the weightage changes when they resubmit
        goal.awaiting, goal.recommended_weight, goal.manager_reason = "employee", weight, reason
        owner = db.get(User, goal.owner_id)
        audit.record(db, caller.id, "goal.recommend", "goal", goal.id, title=goal.title, employee=owner.name, before=goal.weight, after=weight, reason=reason)
        db.commit()
        out = _goal_out(db, goal)
        out["note"] = f"Sent back to {owner.name.split()[0]} with your recommendation. The goal comes back to you when they resubmit it."
        return out
    before, goal.weight = goal.weight, weight
    goal.modified_from, goal.modified_reason, goal.modified_at, goal.modified_ack = before, reason, clock.now(), False  # the employee sees this until they acknowledge it
    total = db.scalar(select(func.coalesce(func.sum(Goal.weight), 0)).where(
        Goal.owner_id == goal.owner_id, Goal.cycle_id == goal.cycle_id, Goal.status.not_in(NOT_AGREED))) or 0
    owner = db.get(User, goal.owner_id)
    audit.record(db, caller.id, "goal.weightage", "goal", goal.id, title=goal.title, employee=owner.name, before=before, after=weight, reason=reason,
                 weights_total=int(total))
    db.commit()
    out = _goal_out(db, goal)
    out["weights_total"] = int(total)
    out["note"] = None if total <= MAX_TOTAL_WEIGHTAGE else f"The agreed goal weightages for {owner.name} add up to {int(total)}, over the maximum of {MAX_TOTAL_WEIGHTAGE}."
    return out


def acknowledge_goal_change(db: Session, caller: Caller, goal_id: int) -> dict:
    """The employee has seen their manager's change to the goal's weightage."""
    goal = own_goal(db, caller, goal_id)
    goal.modified_ack = True
    audit.record(db, caller.id, "goal.change_seen", "goal", goal.id, title=goal.title)
    db.commit()
    return _goal_out(db, goal)


def resubmit_goal(db: Session, caller: Caller, goal_id: int, weight: int | None) -> dict:
    """The employee reviews the manager's recommendation on a proposed goal and sends it back (accepting it, or with their own weightage)."""
    goal = own_goal(db, caller, goal_id)
    if goal.status not in NOT_AGREED or (goal.awaiting or "manager") != "employee":
        raise HTTPException(409, "Nothing to resubmit: your manager has not sent this goal back")
    new = goal.recommended_weight if weight is None else weight
    if new is None or not 0 <= new <= 100:
        raise HTTPException(422, "Weightage must be between 0 and 100")
    _check_goal_weightage(db, goal.owner_id, goal.cycle_id, new, old_weight=goal.weight, exclude_goal_id=goal.id)
    before, goal.weight = goal.weight, new
    goal.awaiting, goal.recommended_weight = "manager", None  # manager_reason stays, so the manager sees what this answers
    audit.record(db, caller.id, "goal.resubmit", "goal", goal.id, title=goal.title, before=before, after=new, reason=goal.manager_reason)
    db.commit()
    return _goal_out(db, goal)


def reject_goal(db: Session, caller: Caller, goal_id: int, reason: str) -> dict:
    """The manager rejects a goal the employee proposed. It stays visible to the employee (with the reason) until they delete it or propose
    a new one. Managers cannot delete goals; only the employee can."""
    goal = visible_goal(db, caller, goal_id)
    if goal.owner_id not in caller.report_ids:
        raise HTTPException(403, "Only the employee's manager can reject a goal")
    cycles.require_open_id(db, goal.cycle_id)
    if goal.status == "rejected":
        raise HTTPException(409, "This goal is already rejected")
    if goal.status not in NOT_AGREED:
        raise HTTPException(409, "Only a proposed goal can be rejected. For an agreed goal, use Modify, or the employee can ask to delete it.")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(422, "Give a reason, so the employee knows why")
    try:
        reason = check_input(reason)[:300]
    except ValueError as e:
        raise HTTPException(422, str(e))
    goal.status, goal.manager_reason, goal.awaiting, goal.recommended_weight = "rejected", reason, "employee", None
    owner = db.get(User, goal.owner_id)
    audit.record(db, caller.id, "goal.reject", "goal", goal.id, title=goal.title, employee=owner.name, reason=reason)
    db.commit()
    return _goal_out(db, goal)


def agree_goal(db: Session, caller: Caller, goal_id: int) -> dict:
    """The manager agrees a direct report's draft goal; it becomes active and counts toward progress."""
    goal = visible_goal(db, caller, goal_id)
    if goal.owner_id not in caller.report_ids:
        raise HTTPException(403, "Only the employee's manager can agree a goal")
    cycles.require_open_id(db, goal.cycle_id)
    if goal.status == "rejected":
        raise HTTPException(409, "This goal was rejected. The employee can delete it or propose a new one.")
    if goal.status not in NOT_AGREED:
        raise HTTPException(409, "This goal is already agreed")
    if (goal.awaiting or "manager") == "employee":
        raise HTTPException(409, "This goal is back with the employee to review your recommendation. Agree it after they resubmit.")
    goal.status = "active"
    total = db.scalar(select(func.coalesce(func.sum(Goal.weight), 0)).where(
        Goal.owner_id == goal.owner_id, Goal.cycle_id == goal.cycle_id, Goal.status.not_in(NOT_AGREED))) or 0
    owner = db.get(User, goal.owner_id)
    audit.record(db, caller.id, "goal.agree", "goal", goal.id, title=goal.title, employee=owner.name, weights_total=int(total))
    db.commit()
    out = _goal_out(db, goal)
    out["weights_total"] = int(total)
    out["note"] = None if total <= MAX_TOTAL_WEIGHTAGE else f"The agreed goal weightages for {owner.name} add up to {int(total)}, over the maximum of {MAX_TOTAL_WEIGHTAGE}."
    return out


def goal_evidence(db: Session, caller: Caller, goal_id: int) -> dict:
    goal = visible_goal(db, caller, goal_id)
    rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot).join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .where(GoalJiraLink.goal_id == goal.id)).all()
    scores = effort_levels(db, db.get(User, goal.owner_id), cycles.goal_cycle_ids(db, current_cycle(db, caller)))
    return {
        "goal": _goal_out(db, goal),
        "jira": [{"link_id": l.id, "key": s.issue_key, **{k: v for k, v in s.fields.items() if k not in _PRIVATE_FIELDS}, "contribution_role": l.contribution_role, "contribution_roles": link_roles(l),
                  "contribution_note": l.contribution_note, "approval_status": l.approval_status, "manager_comment": l.manager_comment,
                  **scores.get(l.id, {}), "fetched_at": s.fetched_at.isoformat(), "flagged": s.flagged_reason}
                 for l, s in rows],
    }


def _upsert_snapshot(db: Session, issue: dict) -> JiraIssueSnapshot:
    """Insert or refresh the allowlisted snapshot. Safe when two refreshes run at once (two tabs, or Home and the Jira page)."""
    fields, flagged = to_snapshot(issue)
    query = select(JiraIssueSnapshot).where(JiraIssueSnapshot.issue_key == issue["key"])
    snap = db.scalar(query)
    if snap is None:
        try:
            with db.begin_nested():  # savepoint: a parallel refresh may insert the same key first
                snap = JiraIssueSnapshot(issue_key=issue["key"], project_key=fields["project_key"], fields=fields, flagged_reason=flagged)
                db.add(snap)
            return snap
        except IntegrityError:
            snap = db.scalar(query)
    snap.fields, snap.flagged_reason, snap.fetched_at = fields, flagged, clock.now()
    db.flush()
    return snap


_STOP = {"a", "an", "and", "the", "in", "of", "for", "to", "with", "on", "by", "from", "into", "add", "fix", "improve", "update",
         "write", "draft", "new", "all", "one", "two", "is", "are", "be", "s"}


def _stems(text: str) -> set[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 2]
    return {(w[:-1] if w.endswith("s") and len(w) > 3 else w)[:5] for w in words}  # crude stem: "tests" and "test" match


def _suggest_goal(summary: str, profiles: dict[int, set[str]]) -> int | None:
    """Keyword overlap between the issue summary and each goal's text and already-linked issues. A hint, not AI, never auto-linked."""
    words = _stems(summary)
    best, best_score = None, 0
    for goal_id, stems in profiles.items():
        score = len(words & stems)
        if score > best_score:
            best, best_score = goal_id, score
    return best


# Any issue the user worked on this cycle, even if it now sits with someone else. Comment authors are matched by the adapter from
# each issue's comments, because JQL has no comment-author field (needs verification against your Jira version or apps).
CANDIDATE_JQL = ('(assignee = currentUser() OR assignee WAS currentUser() OR worklogAuthor = currentUser() OR status CHANGED BY currentUser()'
                 ' OR reporter = currentUser() OR watcher = currentUser()) AND updated >= "{start}"')
QUERY_NOTE = "Plus issues you commented on, matched from each issue's comments."
INVOLVEMENT_TEXT = {"past_assignee": "you were the assignee", "commented": "you commented", "logged_work": "you logged work",
                    "changed_status": "you moved its status", "reporter": "you reported it", "watcher": "you watched"}


def _relation(issue: dict, how: list[str]) -> str:
    """Why an issue is in the list, e.g. 'Kai Demo assigned · you were the assignee, you commented'."""
    if "assignee" in how:
        return "assigned to you"
    who = (issue["fields"].get("assignee") or {}).get("displayName") or "Unassigned"
    return f"{who} assigned · " + ", ".join(INVOLVEMENT_TEXT[h] for h in how[:2])


_SEARCH_LOCKS: dict[int, threading.Lock] = {}
_SEARCH_LOCKS_GUARD = threading.Lock()


def search_jira_candidates(db: Session, caller: Caller, custom_jql: str | None = None, provider_factory=None) -> dict:
    """One refresh at a time per person, so two overlapping ones (a timer and a change notice, say) cannot interleave and show different answers."""
    with _SEARCH_LOCKS_GUARD:
        lock = _SEARCH_LOCKS.setdefault(caller.id, threading.Lock())
    with lock:
        return _search_jira_candidates(db, caller, custom_jql, provider_factory)


def _search_jira_candidates(db: Session, caller: Caller, custom_jql: str | None = None, provider_factory=None) -> dict:
    """User-triggered refresh: reads candidate issues through the adapter and stores allowlisted snapshots.

    `custom_jql` is the edited query from the screen. A blank or unchanged query runs the standard candidate search.
    With a `provider_factory` (and AUTO_LINK on) issues that are not linked yet are linked to a goal automatically, using the skill file.
    """
    cycle = current_cycle(db, caller)
    default_jql = CANDIDATE_JQL.format(start=cycle.start_date.isoformat())
    custom = (custom_jql or "").strip()
    use_custom = bool(custom) and " ".join(custom.split()) != " ".join(default_jql.split())
    jql = custom if use_custom else default_jql
    if not caller.user.jira_account_id:
        return {"available": False, "reason": "No Jira account is connected for this user.", "issues": [], "jql": jql}
    try:
        adapter = get_adapter()
        if use_custom:
            if not hasattr(adapter, "search_jql"):
                raise HTTPException(422, "Editing the query is not available for this Jira connection")
            from .jira_adapter.jql import JqlError
            try:
                issues = adapter.search_jql(caller.user.jira_account_id, custom)
            except JqlError as e:
                raise HTTPException(422, f"Query not understood: {e}")
        else:
            issues = adapter.search_candidates(caller.user.jira_account_id, cycle.start_date)
    except (JiraUnavailable, NotImplementedError) as e:
        return {"available": False, "reason": f"Jira is unavailable ({e}). You can still add non-Jira evidence.", "issues": [], "jql": jql}
    _ensure_goals(db, caller)
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed").order_by(Goal.id)).all()
    links = db.execute(select(JiraIssueSnapshot, GoalJiraLink).join(GoalJiraLink, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                       .where(GoalJiraLink.goal_id.in_([g.id for g in goals]))).all()
    linked = {s.issue_key: l for s, l in links}
    open_goals = [g for g in goals if g.status in ("active", "at_risk")]
    profiles = {g.id: _stems(f"{g.title} {g.success_criteria}") for g in open_goals}
    # Customer stories and bugs with no better match go to the Customer Success goal, if there is one.
    customer_goal = next((g.id for g in open_goals if g.category == CUSTOMER_SUCCESS), None)
    for s, l in links:
        if l.goal_id in profiles:
            profiles[l.goal_id] |= _stems(s.fields.get("summary", ""))

    def suggest(fields: dict) -> int | None:
        return _suggest_goal(fields.get("summary", ""), profiles) or (customer_goal if fields.get("issue_type") in CUSTOMER_ISSUE_TYPES else None)

    pairs = [(issue, _upsert_snapshot(db, issue)) for issue in issues]
    db.commit()  # release the database write lock before any model call: the AI below can take many seconds, and other people's requests (a manager agreeing a goal) must not wait for it
    locked = appraisal_submitted(db, caller.id, cycle.id)  # submitted: evidence is read-only, so nothing is linked automatically either
    if provider_factory is not None and settings().auto_link and not locked:
        _auto_link(db, caller, pairs, open_goals, linked, provider_factory)
        db.commit()
    guesses = _guess_types(db, caller, pairs, linked, provider_factory) if provider_factory is not None and settings().auto_link and not locked else {}
    scores = effort_levels(db, caller.user, cycles.goal_cycle_ids(db, cycle))  # after auto-linking, so new links have a level too
    goal_type_of = {g.id: g.category for g in goals}
    out = []
    for issue, snap in pairs:
        how = involvement(issue, caller.user.jira_account_id)
        assigned = "assignee" in how
        link = linked.get(snap.issue_key)
        out.append({"key": snap.issue_key, **{k: v for k, v in snap.fields.items() if k not in _PRIVATE_FIELDS}, "flagged": snap.flagged_reason, "assigned_to_me": assigned,
                    "involvement": how, "relation": _relation(issue, how),
                    "linked_goal_id": link.goal_id if link else None, "linked_goal_type": goal_type_of.get(link.goal_id) if link else None, "link_id": link.id if link else None,
                    "contribution_role": link.contribution_role if link else None,
                    "contribution_roles": link_roles(link) if link else [],
                    "contribution_note": link.contribution_note if link else None,
                    **(scores.get(link.id, {}) if link else {"effort": None, "effort_basis": None}),
                    "approval_status": link.approval_status if link else None, "manager_comment": link.manager_comment if link else None,
                    "suggested_type": (guesses.get(snap.issue_key) or {}).get("goal_type"), "suggested_reason": (guesses.get(snap.issue_key) or {}).get("reason"),
                    "auto_linked": bool(link.auto_linked) if link else False, "auto_reason": link.auto_reason if link else None,
                    "suggested_goal_id": None if (link or snap.flagged_reason) else suggest(snap.fields)})
    # Resolved and unlinked first (newest first), then in-progress, then linked, then flagged.
    def rank(i: dict) -> tuple:
        group = 3 if i["flagged"] else 2 if i["linked_goal_id"] else 0 if i["resolved"] else 1
        return group, "".join(chr(255 - ord(c)) for c in (i["resolved"] or i["updated"] or ""))
    out.sort(key=rank)
    audit.record(db, caller.id, "jira.refresh", "user", caller.id, count=len(out))
    db.commit()
    return {"available": True, "appraisal_locked": locked, "source": settings().jira_mode, "jql": jql, "default_jql": default_jql, "query_note": None if use_custom else QUERY_NOTE, "refreshed_at": clock.now().isoformat() + "Z", "issues": out}


def _default_role(how: list[str]) -> str:
    """A sensible starting role from how the employee worked on the issue."""
    if {"assignee", "past_assignee", "logged_work"} & set(how):
        return "implementer"
    if "reporter" in how:
        return "owner"
    return "coordinator" if "changed_status" in how else "reviewer"


_AUTO_TRIED: set[tuple] = set()  # (user, issue, skill version): an issue is sent to the model once per skill version, so polling stays cheap


def _auto_link(db: Session, caller: Caller, pairs: list, open_goals: list, linked: dict, provider_factory) -> None:
    """Links every unlinked, unflagged issue to the goal the skill file points to. Edits and removals by the employee are kept:
    an issue the employee removed is never linked again. Issues the model says fit no goal stay unlinked for the employee to pick."""
    if not open_goals:
        return
    skipped = set(db.scalars(select(JiraAutoLinkSkip.issue_key).where(JiraAutoLinkSkip.user_id == caller.id)).all())
    # An issue is tried again when the skill file or the set of open goals changes.
    version = (goal_suggest.skill_version(), tuple(sorted(g.id for g in open_goals)))
    todo = [(issue, snap) for issue, snap in pairs if snap.issue_key not in linked and not snap.flagged_reason and snap.issue_key not in skipped
            and (caller.id, snap.issue_key, version) not in _AUTO_TRIED]
    if not todo:
        return
    _AUTO_TRIED.update((caller.id, snap.issue_key, version) for _, snap in todo)
    sent = [{"goal_id": g.id, "goal_type": g.category, "title": g.title, "success_criteria": g.success_criteria or ""} for g in open_goals]
    facts = []
    for issue, snap in todo:
        how = involvement(issue, caller.user.jira_account_id or "")
        facts.append({"key": snap.issue_key, "summary": snap.fields.get("summary", ""), "issue_type": snap.fields.get("issue_type", ""),
                      "status": snap.fields.get("status", ""), "relation": _relation(issue, how) if how else "visible to you"})
    provider_name = None
    try:
        provider = provider_factory()
        picks, source, provider_name = goal_suggest.assign(provider, facts, sent), "ai", provider.name
    except (NudgeFailed, ModelUnavailable):  # model down or output unusable: fixed keyword rules
        picks, source = {}, "rules"
        for f in facts:
            top = goal_suggest.rule_based(f, sent)[:1]
            if top:
                picks[f["key"]] = top[0]
    made = 0
    for issue, snap in todo:
        pick = picks.get(snap.issue_key)
        if not pick:
            continue
        how = involvement(issue, caller.user.jira_account_id or "")
        link = GoalJiraLink(goal_id=pick["goal_id"], snapshot_id=snap.id, linked_by=caller.id, contribution_role=_default_role(how),
                            contribution_note="", approval_status="not_sent", linked_as_done=bool(snap.fields.get("resolved")),
                            auto_linked=True, auto_reason=f"{pick['reason']} ({pick['confidence']} confidence, {'AI' if source == 'ai' else 'keyword rules'})"[:300])
        db.add(link)
        db.flush()
        linked[snap.issue_key] = link
        made += 1
    audit.record(db, caller.id, "goal.auto_link", "user", caller.id, source=source, provider=provider_name, issues=len(todo), linked=made)


_TYPE_GUESS: dict[tuple, dict | None] = {}  # (user, issue, skill version) -> the goal type the skill file points to


def _guess_types(db: Session, caller: Caller, pairs: list, linked: dict, provider_factory) -> dict[str, dict]:
    """For issues that are still unlinked: which goal TYPE the skill file says they belong to, even when the employee has no goal of that
    type yet (then the screen says "Suggested: Customer Success" and the issue links itself once such a goal is agreed). Not stored."""
    version = goal_suggest.skill_version()
    unlinked = [(issue, snap) for issue, snap in pairs if snap.issue_key not in linked and not snap.flagged_reason]
    todo = [(issue, snap) for issue, snap in unlinked if (caller.id, snap.issue_key, version) not in _TYPE_GUESS][:goal_suggest.MAX_ASSIGN_ISSUES]
    if todo:
        types = [{"goal_id": n + 1, "goal_type": t["label"], "title": t["label"], "success_criteria": t["hint"]} for n, t in enumerate(goal_types(db))]
        label_of = {t["goal_id"]: t["goal_type"] for t in types}
        facts = []
        for issue, snap in todo:
            how = involvement(issue, caller.user.jira_account_id or "")
            facts.append({"key": snap.issue_key, "summary": snap.fields.get("summary", ""), "issue_type": snap.fields.get("issue_type", ""),
                          "status": snap.fields.get("status", ""), "relation": _relation(issue, how) if how else "visible to you"})
        try:
            picks = goal_suggest.assign(provider_factory(), facts, types)
        except (NudgeFailed, ModelUnavailable):
            picks = {}
            for f in facts:
                top = goal_suggest.rule_based(f, types)[:1]
                if top:
                    picks[f["key"]] = top[0]
        for f in facts:
            p = picks.get(f["key"])
            _TYPE_GUESS[(caller.id, f["key"], version)] = {"goal_type": label_of[p["goal_id"]], "reason": p["reason"], "confidence": p["confidence"]} if p else None
    return {snap.issue_key: g for _, snap in unlinked if (g := _TYPE_GUESS.get((caller.id, snap.issue_key, version)))}


SENDABLE = ("not_sent", "changes_requested")  # a link can be sent to the manager from either state


def submit_links_for_approval(db: Session, caller: Caller, link_ids: list[int] | None) -> dict:
    """The employee sends the chosen links to their manager (none chosen = every link that is waiting). Nothing goes to the manager before this:
    linking, and linking by the app, only prepares the link."""
    q = (select(GoalJiraLink, JiraIssueSnapshot).join(Goal, Goal.id == GoalJiraLink.goal_id)
         .join(JiraIssueSnapshot, JiraIssueSnapshot.id == GoalJiraLink.snapshot_id).where(Goal.owner_id == caller.id))
    if link_ids is not None:
        q = q.where(GoalJiraLink.id.in_(link_ids))
    rows = db.execute(q).all()
    if link_ids is not None and {l.id for l, _ in rows} != set(link_ids):
        raise HTTPException(404, "Not found")  # one of them is not yours
    require_unlocked(db, caller.id, current_cycle(db, caller).id)
    sent = skipped = 0
    for link, snap in rows:
        if snap.flagged_reason or (link.approval_status or "not_sent") not in SENDABLE:
            skipped += 1
            continue
        link.approval_status, link.manager_comment, link.approved_by, link.approved_at = "pending", None, None, None
        sent += 1
    if not caller.user.manager_id and sent:
        raise HTTPException(409, "You have no manager to send these to")
    audit.record(db, caller.id, "goal.jira_submit", "user", caller.id, sent=sent, skipped=skipped)
    db.commit()
    return {"sent": sent, "skipped": skipped}


def update_jira_link(db: Session, caller: Caller, link_id: int, goal_id: int | None, role: str | None, note: str, roles: list[str] | None = None) -> dict:
    """The goal owner edits a link: move it to another goal, change the role or the note."""
    link = db.get(GoalJiraLink, link_id)
    if not link:
        raise HTTPException(404, "Not found")
    goal = own_goal(db, caller, link.goal_id)
    require_unlocked(db, caller.id, goal.cycle_id)
    role, roles = _pick_roles(role, roles)
    target = goal
    if goal_id is not None and goal_id != link.goal_id:
        target = own_goal(db, caller, goal_id)
        if db.scalar(select(GoalJiraLink).where(GoalJiraLink.goal_id == target.id, GoalJiraLink.snapshot_id == link.snapshot_id)):
            raise HTTPException(409, "This issue is already linked to that goal")
    before = (link.goal_id, tuple(link_roles(link)), link.contribution_role)
    link.goal_id, link.contribution_role, link.contribution_roles, link.contribution_note = target.id, role, roles, (note or "")[:2000]
    link.auto_linked = False  # the employee has reviewed it
    if (link.goal_id, tuple(roles), role) != before:  # goal or role changed: the manager looks again
        link.approval_status, link.manager_comment, link.approved_by, link.approved_at = "not_sent", None, None, None  # to be sent again
    audit.record(db, caller.id, "goal.jira_link_edit", "goal", target.id, link_id=link_id, from_goal=before[0], from_role=before[2])
    db.commit()
    return {"link_id": link.id, "goal_id": link.goal_id}


def suggest_goal_for_issue(db: Session, caller: Caller, issue_key: str, provider_factory) -> dict:
    """AI suggestions for which of the caller's goals (and goal type) an issue fits. A hint only: nothing is linked."""
    cycle = current_cycle(db, caller)
    _ensure_goals(db, caller)
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed").order_by(Goal.id)).all()
    if not goals:
        raise HTTPException(409, "You have no goals yet. Add a goal first.")
    try:
        issue = get_adapter().get_issue(issue_key, caller.user.jira_account_id or "")
    except (JiraUnavailable, NotImplementedError):
        raise HTTPException(503, "Jira is unavailable; choose the goal yourself")
    if issue is None:
        raise HTTPException(404, "Not found")  # the caller cannot see this issue in Jira
    snap = _upsert_snapshot(db, issue)
    if snap.flagged_reason:
        raise HTTPException(409, snap.flagged_reason)  # instruction-like text stays out of AI input
    how = involvement(issue, caller.user.jira_account_id or "")
    facts = {"key": snap.issue_key, "summary": snap.fields.get("summary", ""), "issue_type": snap.fields.get("issue_type", ""),
             "status": snap.fields.get("status", ""), "relation": _relation(issue, how) if how else "visible to you"}
    sent = [{"goal_id": g.id, "goal_type": g.category, "title": g.title, "success_criteria": g.success_criteria or ""} for g in goals]
    by_id = {g["goal_id"]: g for g in sent}
    provider_name = None
    try:
        provider = provider_factory()
        picks, source, provider_name = goal_suggest.suggest(provider, facts, sent), "ai", provider.name
    except (NudgeFailed, ModelUnavailable):  # model down or output unusable: fixed keyword rules
        picks, source = goal_suggest.rule_based(facts, sent), "rules"
    audit.record(db, caller.id, "goal.suggest", "user", caller.id, issue_key=issue_key, source=source, provider=provider_name, count=len(picks))
    db.commit()
    return {"issue_key": issue_key, "source": source,
            "suggestions": [{**p, "goal_type": by_id[p["goal_id"]]["goal_type"], "goal": by_id[p["goal_id"]]["success_criteria"] or by_id[p["goal_id"]]["title"]}
                            for p in picks]}


def appraisal_submitted(db: Session, user_id: int, cycle_id: int) -> bool:
    return db.scalar(select(SelfAppraisal.id).where(SelfAppraisal.employee_id == user_id, SelfAppraisal.cycle_id == cycle_id, SelfAppraisal.status == "submitted")) is not None


def require_unlocked(db: Session, user_id: int, cycle_id: int) -> None:
    """Once the self-appraisal is submitted, My goals and Jira evidence are read-only (HR can reopen the appraisal)."""
    if appraisal_submitted(db, user_id, cycle_id):
        raise HTTPException(409, "Your self-appraisal is submitted, so My goals and Jira evidence are read-only. HR can reopen it if something has to change.")


def link_jira_issue(db: Session, caller: Caller, goal_id: int, issue_key: str, role: str | None, note: str, roles: list[str] | None = None) -> dict:
    goal = own_goal(db, caller, goal_id)
    cycles.require_open_id(db, goal.cycle_id)
    require_unlocked(db, caller.id, goal.cycle_id)
    role, roles = _pick_roles(role, roles)
    try:
        issue = get_adapter().get_issue(issue_key, caller.user.jira_account_id or "")
    except (JiraUnavailable, NotImplementedError):
        raise HTTPException(503, "Jira is unavailable; add non-Jira evidence instead")
    if issue is None:
        raise HTTPException(404, "Not found")  # the caller cannot see this issue in Jira
    snap = _upsert_snapshot(db, issue)
    if snap.flagged_reason:
        raise HTTPException(409, snap.flagged_reason)
    if db.scalar(select(GoalJiraLink).where(GoalJiraLink.goal_id == goal.id, GoalJiraLink.snapshot_id == snap.id)):
        raise HTTPException(409, "This issue is already linked to this goal")
    link = GoalJiraLink(goal_id=goal.id, snapshot_id=snap.id, linked_by=caller.id, contribution_role=role, contribution_roles=roles,
                        contribution_note=(note or "")[:2000], approval_status="not_sent", linked_as_done=bool(snap.fields.get("resolved")))
    db.add(link)
    db.flush()
    for skip in db.scalars(select(JiraAutoLinkSkip).where(JiraAutoLinkSkip.user_id == caller.id, JiraAutoLinkSkip.issue_key == issue_key)):
        db.delete(skip)
    audit.record(db, caller.id, "goal.jira_link", "goal", goal.id, issue_key=issue_key, role=role)
    db.commit()
    return {"link_id": link.id, "goal_id": goal.id, "key": issue_key}


def unlink_jira_issue(db: Session, caller: Caller, link_id: int) -> None:
    """The goal owner can unlink any of their links. Their manager can unlink one only while it is reopened in Jira."""
    from .reopened import is_reopened

    link = db.get(GoalJiraLink, link_id)
    if not link:
        raise HTTPException(404, "Not found")
    goal = visible_goal(db, caller, link.goal_id)  # 404 for people who cannot see the goal
    cycles.require_open_id(db, goal.cycle_id)
    if goal.owner_id == caller.id:  # the manager can still unlink a reopened issue
        require_unlocked(db, caller.id, goal.cycle_id)
    snap = db.get(JiraIssueSnapshot, link.snapshot_id)
    reopened = is_reopened(link, snap)
    if goal.owner_id != caller.id:
        if not (goal.owner_id in caller.report_ids and reopened):
            raise HTTPException(403, "Only the goal owner can unlink this. Managers can unlink an issue only when it was reopened in Jira.")
    db.delete(link)
    if not db.scalar(select(JiraAutoLinkSkip).where(JiraAutoLinkSkip.user_id == goal.owner_id, JiraAutoLinkSkip.issue_key == snap.issue_key)):
        db.add(JiraAutoLinkSkip(user_id=goal.owner_id, issue_key=snap.issue_key))  # do not link it again automatically
    audit.record(db, caller.id, "goal.jira_unlink", "goal", link.goal_id, link_id=link_id, issue_key=snap.issue_key,
                 reason="reopened" if reopened else None, owner_id=goal.owner_id)
    db.commit()



def outcome_label(goal: Goal, evidence_count: int, cycle: ReviewCycle) -> str:
    """Fixed rules, never the model (blueprint section 6.1 and v1 section 7.5)."""
    if goal.status == "completed":
        return "achieved" if evidence_count else "unverified"
    if settings().today > cycle.end_date:
        return "delayed"
    return "partially_achieved" if evidence_count else "not_started"


def appraisal_out(db: Session, ap: SelfAppraisal) -> dict:
    cycle = db.get(ReviewCycle, ap.cycle_id)
    claims = db.scalars(select(AppraisalClaim).where(AppraisalClaim.appraisal_id == ap.id).order_by(AppraisalClaim.id)).all()
    goals = db.scalars(select(Goal).where(Goal.owner_id == ap.employee_id, Goal.cycle_id == ap.cycle_id, Goal.status != "closed",
                                          Goal.status.not_in(NOT_AGREED)).order_by(Goal.id)).all()
    out = []
    for g in goals:
        gc = [c for c in claims if c.goal_id == g.id]
        evidence = _goal_out(db, g)
        out.append({"goal_id": g.id, "title": g.title, "weight": g.weight, "metric": evidence["metric"],
                    "outcome": outcome_label(g, evidence["linked_jira"], cycle),
                    "claims": [{"text": c.claim_text, "source_type": c.source_type, "evidence_refs": c.evidence_refs, "label": c.label} for c in gc]})
    return {"id": ap.id, "cycle": cycle.code, "employee_id": ap.employee_id, "status": ap.status, "version": ap.version,
            "summary": ap.summary, "questions": ap.questions, "goals": out}


def draft_self_appraisal(db: Session, caller: Caller, provider: Provider) -> dict:
    cycle = current_cycle(db, caller)
    cycles.require_open(cycle)
    ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
    if ap and ap.status == "submitted":
        raise HTTPException(409, "Already submitted; ask for it to be reopened")
    context = self_appraisal.build_context(db, caller.id, cycle)
    # The agent plans, calls read-only tools over these same records, observes and drafts; if it cannot finish, the
    # single-call draft runs instead. Either way only a draft is saved: the employee submits.
    agent_trace, drafted_by = None, "single_call"
    try:
        if settings().appraisal_agent:
            try:
                drafts, agent_trace = appraisal_agent.run(provider, context, {"status": ap.status, "version": ap.version} if ap else None)
                drafted_by = "agent"
            except appraisal_agent.AgentFailed as e:
                agent_trace = {"plan": [], "steps": [], "result": f"fell back to the single-call draft: {e}"}
                drafts = self_appraisal.draft(provider, context)
        else:
            drafts = self_appraisal.draft(provider, context)
    except (ModelUnavailable, ModelRefused) as e:
        raise HTTPException(503, f"{e} The manual workflow still works.")
    except self_appraisal.DraftFailed as e:
        raise HTTPException(502, str(e))
    if ap is None:
        ap = SelfAppraisal(cycle_id=cycle.id, employee_id=caller.id, status="draft", version=1)
        db.add(ap)
        db.flush()
    else:
        ap.version += 1
        db.query(AppraisalClaim).filter(AppraisalClaim.appraisal_id == ap.id).delete()
    ap.summary = " ".join(d["summary"] for d in drafts)
    ap.questions = [q for d in drafts for q in d["questions"]]
    for d in drafts:
        for c in d["claims"]:
            db.add(AppraisalClaim(appraisal_id=ap.id, goal_id=d["goal_id"], claim_text=c["text"], source_type=c["source_type"],
                                  evidence_refs=c["evidence_refs"], label=c["label"]))
    audit.record(db, caller.id, "appraisal.draft", "self_appraisal", ap.id, provider=provider.name,
                 excluded_flagged=context["excluded_flagged_issues"], drafted_by=drafted_by,
                 agent_steps=len(agent_trace["steps"]) if agent_trace else 0)  # metadata only
    db.commit()
    return {**appraisal_out(db, ap), "drafted_by": drafted_by, "agent": agent_trace}


def _undescribed_links(db: Session, caller: Caller, cycle: ReviewCycle) -> int:
    """Jira issues linked to the caller's agreed goals that have no 1-2 line description yet (flagged issues are left out)."""
    return db.scalar(select(func.count()).select_from(GoalJiraLink)
                     .join(Goal, GoalJiraLink.goal_id == Goal.id).join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                     .where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.not_in(NOT_AGREED),
                            GoalJiraLink.work_summary.is_(None), JiraIssueSnapshot.flagged_reason.is_(None))) or 0


# ---------------- stay-on-track coach ----------------

_TIP_CACHE: dict[tuple, dict] = {}  # (user, demo date, context fingerprint) -> tips; avoids a model call on every page load


def coach(db: Session, caller: Caller, provider_factory, refresh: bool = False) -> dict:
    """Daily and weekly status, follow-up reminders (fixed rules) and up to three tips (AI, with a fixed-rule fallback)."""
    cycle = current_cycle(db, caller)
    today = settings().today
    closed = not cycles.is_open(cycle)  # a past cycle HR switched to: show its status, but no follow-ups or tips

    def days(dt):
        """Whole days between a record and today; records and today share the demo-aware clock (clock.py)."""
        return None if dt is None else (today - dt.date()).days

    _ensure_goals(db, caller)
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed",
                                          Goal.status.not_in(NOT_AGREED)).order_by(Goal.id)).all()  # drafts are not followed up yet

    # Evidence per goal, with dates.
    links = db.execute(select(GoalJiraLink, JiraIssueSnapshot).join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                       .where(GoalJiraLink.goal_id.in_([g.id for g in goals]))).all()
    dated = [(l.goal_id, l.created_at) for l, _ in links]
    linked_keys = {s.issue_key for _, s in links}

    # Resolved Jira work still to link (read through the adapter; nothing is stored here).
    to_link, jira_ok = [], True
    if caller.user.jira_account_id and not closed:
        try:
            for issue in get_adapter().search_candidates(caller.user.jira_account_id, cycle.start_date):
                fields, flagged = to_snapshot(issue)
                if issue["key"] not in linked_keys and not flagged and fields["resolved"]:
                    age = (today - datetime.fromisoformat(fields["resolved"]).date()).days
                    if 0 <= age <= 7:
                        to_link.append({"key": issue["key"], "summary": fields["summary"], "age": age})
        except (JiraUnavailable, NotImplementedError):
            jira_ok = False

    ctx_goals = []
    for n, g in enumerate(goals, 1):
        when = [dt for gid, dt in dated if gid == g.id]
        last = max(when) if when else None
        m = metric_out(g)
        ctx_goals.append({"goal_id": g.id, "number": n, "title": g.title, "category": g.category, "success_criteria": g.success_criteria,
                          "weight": g.weight, "status": g.status, "evidence_items": len(when),
                          "days_since_evidence": max(0, days(last)) if last else None,
                          "progress_pct": m["pct"] if m else None, "measure": m["label"] if m else None,
                          "days_since_progress": (max(0, days(g.metric_updated_at)) if g.metric_updated_at else None) if m else None})
    ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id)) if ap else None
    days_left = (cycle.window_close - today).days
    window_open = cycle.window_open <= today <= cycle.window_close

    # Status: today and this week.
    week = [dt for _, dt in dated if days(dt) is not None and days(dt) <= 7]
    status = {
        "today": {"resolved_to_link": sum(1 for i in to_link if i["age"] <= 1),
                  "evidence_added": sum(1 for _, dt in dated if days(dt) is not None and days(dt) <= 0)},
        "week": {"evidence_added": len(week), "resolved_to_link": len(to_link),
                 "goals_without_recent_evidence": sum(1 for g in ctx_goals if g["status"] != "completed"
                                                      and (g["evidence_items"] == 0 or (g["days_since_evidence"] or 0) >= 14)),
                 "goals_at_risk": sum(1 for g in ctx_goals if g["status"] == "at_risk")},
        "days_left": days_left, "window_close": cycle.window_close.isoformat(), "jira_available": jira_ok, "closed": closed,
    }

    # Follow-ups and reminders, most urgent first. Fixed rules, never the model. Goals are named by type and measure.
    def name(g: dict) -> str:
        return f"{g['category']} · {g['measure'] or g['title']}"

    reminders = []
    if to_link:
        keys = ", ".join(i["key"] for i in to_link[:3])
        reminders.append({"kind": "link", "text": f"Link {len(to_link)} resolved Jira issue{'s' if len(to_link) > 1 else ''} from this week ({keys}).",
                          "action": {"tab": "jira", "issue": to_link[0]["key"], "label": "Link now"}})
    if review and review.status == "clarification_requested":
        reminders.append({"kind": "clarification", "text": "Your manager asked for clarification on your self-appraisal.", "action": {"tab": "appraisal", "label": "Open"}})
    goals_optional = caller.user.is_executive and not goals  # executives: goals are optional, so no appraisal nagging
    if window_open and not goals_optional and (not ap or ap.status != "submitted"):
        if not ap:
            text = f"Start your self-appraisal: the window closes in {days_left} days ({cycle.window_close.day} {cycle.window_close.strftime('%b')})."
        elif undescribed := _undescribed_links(db, caller, cycle):
            text = f"Describe {undescribed} linked Jira issue{'s' if undescribed > 1 else ''} in your self-appraisal; {days_left} days left."
        else:
            text = f"Your draft is ready to review and submit; {days_left} days left."
        reminders.append({"kind": "appraisal", "text": text, "action": {"tab": "appraisal", "label": "Open"}})
    for g in ctx_goals:
        if g["status"] == "at_risk":
            reminders.append({"kind": "at_risk", "text": f"{name(g)} is at risk: add a result or explain the delay.", "action": {"tab": "goals", "label": "View goal"}})
        elif g["status"] == "completed":
            continue  # a finished goal needs no new evidence
        elif g["evidence_items"] == 0:
            reminders.append({"kind": "stale", "text": f"{name(g)} has no Jira work linked yet.", "action": {"tab": "jira", "label": "Link Jira work"}})
        elif (g["days_since_evidence"] or 0) >= 14:
            reminders.append({"kind": "stale", "text": f"{name(g)}: nothing new for {g['days_since_evidence']} days.", "action": {"tab": "jira", "label": "Link Jira work"}})
    returned = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.in_(NOT_AGREED),
                                                                      Goal.awaiting == "employee")) or 0
    if returned:
        reminders.append({"kind": "manager", "text": f"Your manager sent back {returned} proposed goal{'s' if returned > 1 else ''} with a recommended weightage. Review and resubmit.",
                          "action": {"tab": "goals", "label": "Review"}})
    changed = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.modified_at.is_not(None),
                                                                     Goal.modified_ack.is_(False))) or 0
    if changed:
        reminders.append({"kind": "manager", "text": f"Your manager changed the weightage of {changed} of your goal{'s' if changed > 1 else ''}.",
                          "action": {"tab": "goals", "label": "See what changed"}})
    rejected = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed",
                                                                      Goal.status == "rejected")) or 0
    if rejected:
        reminders.append({"kind": "manager", "text": f"Your manager rejected {rejected} proposed goal{'s' if rejected > 1 else ''}. See why, then delete or replace {'them' if rejected > 1 else 'it'}.",
                          "action": {"tab": "goals", "label": "See why"}})
    changes = db.scalar(select(func.count()).select_from(GoalJiraLink).join(Goal, GoalJiraLink.goal_id == Goal.id)
                        .where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", GoalJiraLink.approval_status == "changes_requested")) or 0
    rejected_links = db.scalar(select(func.count()).select_from(GoalJiraLink).join(Goal, GoalJiraLink.goal_id == Goal.id)
                               .where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", GoalJiraLink.approval_status == "rejected")) or 0
    if rejected_links:
        reminders.append({"kind": "manager", "text": f"Your manager rejected {rejected_links} linked Jira issue{'s' if rejected_links > 1 else ''}. See why, then unlink or re-link {'them' if rejected_links > 1 else 'it'}.",
                          "action": {"tab": "jira", "label": "See why"}})
    if changes:
        reminders.append({"kind": "manager", "text": f"Your manager asked for changes on {changes} linked Jira issue{'s' if changes > 1 else ''}.",
                          "action": {"tab": "jira", "label": "Review"}})
    for g in ctx_goals:  # measured goals whose actual value has gone quiet
        if g["progress_pct"] is not None and g["status"] in ("active", "at_risk"):
            quiet = g["days_since_progress"]
            if quiet is None or quiet >= 14:
                when = "has no actual value yet" if quiet is None else f"was last updated {quiet} days ago"
                reminders.append({"kind": "progress", "text": f"{g['category']} · {g['measure']} {when}.",
                                  "action": {"tab": "goals", "label": "Update"}})

    if closed:
        reminders = []

    # Tips: AI when available, cached per user, day and evidence state.
    tip_ctx = {"today": today.isoformat(), "cycle": cycle.code, "window_close": cycle.window_close.isoformat(), "days_left": days_left,
               "appraisal_status": ap.status if ap else "not_started", "open_questions": len(ap.questions) if ap else 0, "goals": ctx_goals}
    key = (caller.id, today.isoformat(), json.dumps(tip_ctx, sort_keys=True, default=str))
    cached = None if refresh else _TIP_CACHE.get(key)
    if closed:
        cached = {"tips": [], "source": "rules", "provider": None, "note": f"{cycles.label(cycle)} is closed, so there are no tips for it."}
    elif not ctx_goals:  # nothing to coach on
        cached = {"tips": [], "source": "rules", "provider": None,
                  "note": "Goals are optional for your role. Add one on My goals if you'd like tips." if caller.user.is_executive
                  else "No agreed goals yet, so there are no tips."}
    if cached is None:
        try:
            provider = provider_factory()
            cached = {"tips": coach_ai.generate(provider, tip_ctx), "source": "ai", "provider": provider.name, "note": None}
            audit.record(db, caller.id, "coach.tips", "user", caller.id, provider=provider.name, count=len(cached["tips"]))
            db.commit()
        except (coach_ai.CoachFailed, ModelUnavailable, ModelRefused) as e:
            cached = {"tips": coach_ai.rule_tips(tip_ctx), "source": "rules", "provider": None, "note": f"AI tips unavailable ({e}); showing fixed-rule tips."}
        except Exception as e:  # e.g. missing credentials when the client is created: the page must still work
            cached = {"tips": coach_ai.rule_tips(tip_ctx), "source": "rules", "provider": None, "note": f"AI tips unavailable ({type(e).__name__}); showing fixed-rule tips."}
        _TIP_CACHE[key] = cached
    by_id = {g["goal_id"]: g for g in ctx_goals}
    tips = [{**t, "goal_number": by_id[t["goal_id"]]["number"] if t["goal_id"] in by_id else None,
             "goal_type": by_id[t["goal_id"]]["category"] if t["goal_id"] in by_id else None} for t in cached["tips"]]
    return {"status": status, "reminders": reminders, "tips": tips, "tips_source": cached["source"], "tips_provider": cached["provider"],
            "tips_note": cached["note"]}


def my_appraisal(db: Session, caller: Caller) -> dict | None:
    cycle = current_cycle(db, caller)
    ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
    return appraisal_out(db, ap) if ap else None


_ACTIVITY = {
    "jira.refresh": lambda d: f"Refreshed Jira evidence ({d.get('count', 0)} candidate issues)",
    "goal.jira_link": lambda d: f"Linked {d.get('issue_key')} as {d.get('role')}",
    "goal.jira_unlink": lambda d: (f"Unlinked {d['issue_key']}" + (" because it was reopened in Jira" if d.get("reason") == "reopened" else ""))
                                  if d.get("issue_key") else "Removed a Jira link",
    "goal.evidence_add": lambda d: "Added a non-Jira contribution",
    "goal.create": lambda d: "Created a goal",
    "appraisal.draft": lambda d: "Drafted the self-appraisal from evidence",
    "appraisal.submit": lambda d: f"Submitted the self-appraisal (version {d.get('version')})",
    "review.acknowledge": lambda d: "Acknowledged the manager review",
    "auth.demo_login": lambda d: "Signed in (demo)",
    "hr.person_add": lambda d: f"Added {d.get('name')} to the organisation",
    "hr.person_remove": lambda d: (f"Removed {d.get('name')} from the organisation"
                                   + (f"; {d['reports']} reports moved to {d.get('reports_moved_to')}" if d.get("reports") else "")),
    "hr.person_move": lambda d: f"Moved {d.get('name')} from {d.get('from_manager')} to {d.get('to_manager')}",
    "goal.progress": lambda d: (f"Recorded progress: {d.get('value')}{(' ' + d['unit']) if d.get('unit') and d['unit'] != '%' else d.get('unit', '')}"
                                + (f" (was {d['previous']})" if d.get("previous") is not None else "")
                                + (f", {d['pct']}% of the way to target" if d.get("pct") is not None else "")),
    "goal.create": lambda d: f"Proposed a {d.get('type', '')} goal: {d.get('title', '')} ({d.get('weight', 0)} weightage)",
    "goal.remove_draft": lambda d: f"Removed a draft goal: {d.get('title', '')}",
    "goal.agree": lambda d: f"Agreed a goal for {d.get('employee')}: {d.get('title')}",
    "goal.weightage": lambda d: f"Weightage of {d.get('title', 'a goal')} changed from {d.get('before')} to {d.get('after')}: {d.get('reason', '')}",
    "goal.edit": lambda d: f"Edited {d.get('title', 'a goal')} ({', '.join(d.get('changed', []))})",
    "goal.change_request": lambda d: f"Asked to change {d.get('title', 'a goal')}: {d.get('reason', '')}",
    "goal.change_approve": lambda d: f"Approved the change to {d.get('title', 'a goal')}",
    "goal.change_decline": lambda d: f"Declined the change to {d.get('title', 'a goal')}: {d.get('comment', '')}",
    "goal.change_withdraw": lambda d: f"Withdrew the change to {d.get('title', 'a goal')}",
    "goal.delete_request": lambda d: f"Asked to delete {d.get('title', 'a goal')}: {d.get('reason', '')}",
    "goal.delete_approve": lambda d: f"Agreed to delete {d.get('title', 'a goal')}",
    "goal.delete_decline": lambda d: f"Declined to delete {d.get('title', 'a goal')}: {d.get('comment', '')}",
    "goal.delete_withdraw": lambda d: f"Withdrew the request to delete {d.get('title', 'a goal')}",
    "goal.change_seen": lambda d: f"Saw the manager's weightage change on {d.get('title', 'a goal')}",
    "goal.reject": lambda d: f"Rejected {d.get('title', 'a goal')}: {d.get('reason', '')}",
    "goal.recommend": lambda d: f"Recommended weightage {d.get('after')} (was {d.get('before')}) for {d.get('title', 'a goal')}: {d.get('reason', '')}",
    "goal.resubmit": lambda d: f"Resubmitted {d.get('title', 'a goal')} with weightage {d.get('after')} (was {d.get('before')})",
    "goal.target": lambda d: f"Set the target: {d.get('label')} from {d.get('start')} to {d.get('target')}{(' ' + d['unit']) if d.get('unit') else ''}",
    "profile.request": lambda d: "Asked HR to update my profile (" + ", ".join(d.get("fields", [])) + ")",
    "profile.withdraw": lambda d: "Withdrew a profile change request",
    "profile.approved": lambda d: f"Approved a profile change for {d.get('employee')}",
    "profile.changed": lambda d: f"Changed and approved a profile update for {d.get('employee')}",
    "profile.rejected": lambda d: f"Rejected a profile change for {d.get('employee')}",
    "hr.record_view": lambda d: f"Opened an employee record (reason: {d.get('reason')})",
    "coach.tips": lambda d: f"Got {d.get('count', 0)} stay-on-track tips ({d.get('provider')})",
    "cycle.apply_self": lambda d: f"Switched my own view to {d.get('code', '').replace('-', ' ')}",
    "cycle.apply_all": lambda d: (f"Switched everyone to {d.get('code', '').replace('-', ' ')}"
                                  + (f" (was {d['previous'].replace('-', ' ')})" if d.get("previous") else "")),
}


def my_activity(db: Session, caller: Caller, limit: int = 60) -> list[dict]:
    """The caller's own audit trail; never anyone else's."""
    rows = db.scalars(select(AuditLog).where(AuditLog.actor_id == caller.id).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                      .limit(limit)).all()
    goal_titles = {g.id: g.title for g in db.scalars(select(Goal).where(Goal.owner_id == caller.id))}
    out = []
    for r in rows:
        text = _ACTIVITY.get(r.action, lambda d: r.action)(r.detail or {})
        goal = goal_titles.get(r.entity_id) if r.entity_type == "goal" else None
        out.append({"at": r.created_at.isoformat(), "action": r.action, "text": text, "goal": goal})
    return out


def undecided_for_submit(db: Session, ap: SelfAppraisal) -> tuple[int, int]:
    """(goals, Jira links) the manager has not decided yet. A goal is decided when it is agreed or rejected; a link when it is approved or rejected.
    Someone with no goals at all (goals are optional for executives) has nothing waiting."""
    goals = db.scalars(select(Goal).where(Goal.owner_id == ap.employee_id, Goal.cycle_id == ap.cycle_id, Goal.status != "closed")).all()
    waiting_goals = sum(1 for g in goals if g.status in NOT_AGREED and g.status != "rejected")
    live = [g.id for g in goals if g.status != "rejected"]
    waiting_links = db.scalar(select(func.count()).select_from(GoalJiraLink).where(GoalJiraLink.goal_id.in_(live), GoalJiraLink.approval_status.not_in(("approved", "rejected")))) if live else 0
    return waiting_goals, int(waiting_links or 0)


def submit_self_appraisal(db: Session, caller: Caller, appraisal_id: int) -> dict:
    ap = visible_appraisal(db, caller, appraisal_id)
    if ap.employee_id != caller.id:
        raise HTTPException(403, "Only the employee can submit their self-appraisal")
    cycles.require_open_id(db, ap.cycle_id)
    if ap.status == "submitted":
        raise HTTPException(409, "Already submitted")
    waiting_goals, waiting_links = undecided_for_submit(db, ap)
    if waiting_goals or waiting_links:
        parts = [f"{waiting_goals} goal{'s' if waiting_goals != 1 else ''}"] if waiting_goals else []
        parts += [f"{waiting_links} Jira link{'s' if waiting_links != 1 else ''}"] if waiting_links else []
        raise HTTPException(409, f"Your manager has not decided on everything yet: {' and '.join(parts)} still waiting. You can submit the self-appraisal once every goal and every Jira approval is approved or rejected.")
    ap.status, ap.submitted_at = "submitted", clock.now()
    audit.record(db, caller.id, "appraisal.submit", "self_appraisal", ap.id, version=ap.version)
    db.commit()
    return appraisal_out(db, ap)


# ---------------- manager and HR ----------------

def manager_reviewees(db: Session, caller: Caller) -> list[dict]:
    if not caller.is_manager:
        raise HTTPException(403, "Managers only")
    cycle = current_cycle(db, caller)
    out = []
    for u in db.scalars(select(User).where(User.id.in_(caller.report_ids)).order_by(User.name)):
        ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == u.id))
        review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id)) if ap else None
        if not ap:
            stage = "not_started"
        elif ap.status != "submitted":
            stage = "draft"
        elif not review:
            stage = "submitted"
        else:
            stage = {"draft": "in_review", "clarification_requested": "clarification_requested",
                     "submitted": "acknowledged" if review.acknowledged_at else "reviewed"}[review.status]
        to_agree = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == u.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.in_(NOT_AGREED), Goal.status != "rejected",
                                                                                       func.coalesce(Goal.awaiting, "manager") != "employee")) or 0
        with_employee = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == u.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.in_(NOT_AGREED), Goal.status != "rejected",
                                                                               Goal.awaiting == "employee")) or 0
        waiting = undecided_for_submit(db, ap) if ap and ap.status == "submitted" else (1, 0)
        approved = bool(ap and ap.status == "submitted" and not any(waiting))  # submitted, and the manager decided every goal and Jira approval
        out.append({"user_id": u.id, "name": u.name, "stage": stage, "appraisal_id": ap.id if ap and ap.status == "submitted" else None,
                    "approved": approved, "rating": review.rating if (review and approved) else None, "feedback": review.feedback if (review and approved) else None,
                    "goals_to_agree": to_agree, "goals_with_employee": with_employee,
                    "change_requests": db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == u.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed",
                                                                                              Goal.change_requested_at.is_not(None))) or 0,
                    "delete_requests": db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == u.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed",
                                                                                              Goal.delete_requested_by == u.id)) or 0})  # goals the person proposed that wait for the manager
    out.sort(key=lambda r: (-(r["goals_to_agree"] + r["delete_requests"] + r["change_requests"] + (r["stage"] == "submitted")), r["name"]))  # people who need you first
    return out


def manager_brief(db: Session, caller: Caller, appraisal_id: int, question: str | None = None) -> dict:
    ap = visible_appraisal(db, caller, appraisal_id)
    if ap.employee_id not in caller.report_ids and not (caller.user.is_hr and not is_leadership(db, ap.employee_id)):
        raise HTTPException(404, "Not found")
    data = appraisal_out(db, ap)
    unverified = [c["text"] for g in data["goals"] for c in g["claims"] if c["label"] == "unverified"]
    facts = [f"{g['title']}: {len([c for c in g['claims'] if c['label'] == 'verified'])} sourced claims, outcome {g['outcome'].replace('_', ' ')}"
             for g in data["goals"]]
    answer = None
    if question:
        question = check_input(question)
        answer = RATING_DECLINE if is_rating_request(question) else "This skeleton answers only with the evidence summary below."
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id))
    saved = {"status": review.status, "feedback": review.feedback, "rating": review.rating} if review else None
    return {"appraisal_id": ap.id, "answer": answer, "summary": facts, "needs_source": unverified, "review": saved,
            "note": "Neutral summary of recorded evidence. The AI does not suggest ratings."}


def save_review(db: Session, caller: Caller, appraisal_id: int, feedback: str, action: str, rating: str | None) -> dict:
    ap = visible_appraisal(db, caller, appraisal_id)
    if ap.employee_id not in caller.report_ids:
        raise HTTPException(403, "Only the assigned manager can review")
    if action not in {"save", "request_clarification", "submit"}:
        raise HTTPException(422, "action must be save, request_clarification or submit")
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id))
    if review is None:
        review = ManagerReview(appraisal_id=ap.id, manager_id=caller.id)
        db.add(review)
    if review.status == "submitted":
        raise HTTPException(409, "Review already submitted")
    review.feedback = check_input(feedback)
    review.rating = rating  # optional HR scale, entered by the manager only
    review.status = {"save": "draft", "request_clarification": "clarification_requested", "submit": "submitted"}[action]
    if action == "submit":
        review.submitted_at = clock.now()
    db.flush()
    audit.record(db, caller.id, f"review.{action}", "manager_review", review.id, appraisal_id=ap.id)
    db.commit()
    return {"appraisal_id": ap.id, "status": review.status}


RATING_STEPS = [x / 2 for x in range(1, 11)]  # 0.5, 1, 1.5 ... 5; 0.5 is the best ("super excellent")


def save_rating(db: Session, caller: Caller, appraisal_id: int, rating: float, feedback: str | None = None) -> dict:
    """The manager enters the rating (0.5 to 5 in steps of 0.5; 0.5 is super excellent). Only a person enters it: the AI never rates.
    Possible once the self-appraisal is submitted and the manager has decided on every goal and Jira approval."""
    ap = visible_appraisal(db, caller, appraisal_id)
    if ap.employee_id not in caller.report_ids:
        raise HTTPException(403, "Only the assigned manager can rate")
    if rating not in RATING_STEPS:
        raise HTTPException(422, "The rating is from 0.5 to 5 in steps of 0.5 (0.5 is super excellent)")
    if ap.status != "submitted":
        raise HTTPException(409, "The employee has not submitted the self-appraisal yet")
    if any(undecided_for_submit(db, ap)):
        raise HTTPException(409, "Decide every goal and Jira approval first")
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id))
    if review is None:
        review = ManagerReview(appraisal_id=ap.id, manager_id=caller.id)
        db.add(review)
        db.flush()
    if review.acknowledged_at:
        raise HTTPException(409, "The employee has acknowledged the review, so the rating can no longer change")
    review.rating = f"{rating:g}"
    if feedback is not None:  # optional: the manager's details or feedback with the rating
        try:
            review.feedback = check_input(feedback.strip()) if feedback.strip() else ""
        except ValueError as e:
            raise HTTPException(422, str(e))
    audit.record(db, caller.id, "review.rating", "manager_review", review.id, appraisal_id=ap.id, rating=review.rating)
    db.commit()
    return {"appraisal_id": ap.id, "rating": review.rating}


def acknowledge_review(db: Session, caller: Caller, appraisal_id: int) -> dict:
    ap = visible_appraisal(db, caller, appraisal_id)
    if ap.employee_id != caller.id:
        raise HTTPException(403, "Only the employee can acknowledge their review")
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id, ManagerReview.status == "submitted"))
    if not review:
        raise HTTPException(409, "There is no submitted review to acknowledge yet")
    if review.acknowledged_at:
        raise HTTPException(409, "Already acknowledged")
    review.acknowledged_at = clock.now()
    audit.record(db, caller.id, "review.acknowledge", "manager_review", review.id, appraisal_id=ap.id)
    db.commit()
    return {"appraisal_id": ap.id, "acknowledged": True, "feedback": review.feedback}


def hr_dashboard(db: Session, caller: Caller) -> dict:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    # HR sees every team's counts (decided 21 December 2026): HR already sees each person's stage on the Organisation chart.
    return hr_dashboard_counts(db, current_cycle(db, caller), hide_small=False)


def hr_dashboard_counts(db: Session, cycle: ReviewCycle, hide_small: bool = True) -> dict:
    """Workflow counts per department; callers check the role first. hide_small hides teams under MIN_COHORT people
    (kept for the executive company view, which must not single anyone out)."""
    teams, totals = [], {"people": 0, "submitted": 0, "reviewed": 0, "acknowledged": 0}
    for d in db.scalars(select(Department).order_by(Department.name)):
        people = db.scalars(select(User.id).where(User.department_id == d.id, User.is_active.is_(True))).all()
        submitted = db.scalar(select(func.count()).select_from(SelfAppraisal).where(
            SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id.in_(people), SelfAppraisal.status == "submitted")) or 0
        reviewed = db.scalar(select(func.count()).select_from(ManagerReview).join(SelfAppraisal, ManagerReview.appraisal_id == SelfAppraisal.id)
                             .where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id.in_(people),
                                    ManagerReview.status == "submitted")) or 0
        acknowledged = db.scalar(select(func.count()).select_from(ManagerReview).join(SelfAppraisal, ManagerReview.appraisal_id == SelfAppraisal.id)
                                 .where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id.in_(people),
                                        ManagerReview.acknowledged_at.is_not(None))) or 0
        totals["people"] += len(people)
        totals["submitted"] += submitted
        totals["reviewed"] += reviewed
        totals["acknowledged"] += acknowledged
        if hide_small and len(people) < MIN_COHORT:
            teams.append({"id": d.id, "team": d.name, "people": len(people), "hidden": True})
        else:
            teams.append({"id": d.id, "team": d.name, "people": len(people), "hidden": False, "submitted": submitted, "reviewed": reviewed,
                          "acknowledged": acknowledged})
    note = (f"Workflow counts only. Teams under {MIN_COHORT} people are hidden; totals include them." if hide_small
            else "Workflow counts by team. Click a team to see each person's progress.")
    return {"cycle": cycle.code, "label": cycles.label(cycle), "type": cycle.cycle_type, "is_open": cycles.is_open(cycle),
            "window_open": cycle.window_open.isoformat(), "window_close": cycle.window_close.isoformat(), "totals": totals, "teams": teams,
            "note": note}


def hr_team_progress(db: Session, caller: Caller, department_id: int) -> dict:
    """One team's cycle progress for HR, as a reporting tree: each person's goals (agreed or waiting), self-appraisal stage and
    review, and for managers what is waiting on them. Workflow status only: never goal text, appraisal text, feedback or ratings.
    Leadership members show their profile only, as everywhere else for HR."""
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    dept = db.get(Department, department_id)
    if not dept:
        raise HTTPException(404, "Not found")
    cycle = current_cycle(db, caller)
    goal_cycles = cycles.goal_cycle_ids(db, cycle)
    everyone = db.scalars(select(User).where(User.is_active.is_(True))).all()
    by_id = {u.id: u for u in everyone}
    members = [u for u in everyone if u.department_id == dept.id]
    reports_of: dict[int, list[int]] = {}
    for u in everyone:
        if u.manager_id:
            reports_of.setdefault(u.manager_id, []).append(u.id)
    dept_names = dict(db.execute(select(Department.id, Department.name)).all())
    aps = {a.employee_id: a for a in db.scalars(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id))}
    reviews = {r.appraisal_id: r for r in db.scalars(select(ManagerReview))}
    goals = db.scalars(select(Goal).where(Goal.cycle_id.in_(goal_cycles))).all()
    goals_of: dict[int, list[Goal]] = {}
    for g in goals:
        goals_of.setdefault(g.owner_id, []).append(g)
    pending_links = dict(db.execute(select(Goal.owner_id, func.count()).select_from(GoalJiraLink).join(Goal, GoalJiraLink.goal_id == Goal.id)
                                    .where(Goal.cycle_id.in_(goal_cycles), GoalJiraLink.approval_status == "pending")
                                    .group_by(Goal.owner_id)).all())

    def goal_counts(uid: int) -> dict:
        gs = goals_of.get(uid, [])
        waiting = [g for g in gs if g.status in NOT_AGREED]
        return {"agreed": len(gs) - len(waiting),
                "waiting_manager": sum((g.awaiting or "manager") == "manager" for g in waiting),
                "with_employee": sum((g.awaiting or "manager") == "employee" for g in waiting)}

    def review_state(uid: int) -> str:
        """none (nothing submitted yet) | pending (submitted, manager not started) | in_progress | done"""
        ap = aps.get(uid)
        if not ap or ap.status != "submitted":
            return "none"
        r = reviews.get(ap.id)
        return "pending" if not r else "done" if r.status == "submitted" else "in_progress"

    people = []
    member_ids = {u.id for u in members}
    for u in sorted(members, key=lambda x: x.name):
        private = dept_names.get(u.department_id) == "Leadership"  # HR sees the profile only
        reps = [r for r in reports_of.get(u.id, []) if dept_names.get(by_id[r].department_id) != "Leadership"]
        team = None
        if reports_of.get(u.id):
            states = [review_state(r) for r in reps]
            team = {"reports": len(reports_of[u.id]),
                    "goals_to_agree": sum(goal_counts(r)["waiting_manager"] for r in reps),
                    "jira_to_approve": sum(pending_links.get(r, 0) for r in reps),
                    "reviews_pending": states.count("pending") + states.count("in_progress"),
                    "reviews_done": states.count("done")}
        ap = aps.get(u.id)
        boss = by_id.get(u.manager_id) if u.manager_id else None
        people.append({
            "id": u.id, "name": u.name, "title": u.title, "manager_id": u.manager_id if u.manager_id in member_ids else None,
            "reports_to": {"name": boss.name, "title": boss.title, "department": dept_names.get(boss.department_id)}
                          if boss and boss.id not in member_ids else None,
            "private": private,
            "goals": None if private else goal_counts(u.id),
            "stage": "not_shown" if private else _stage(ap, reviews.get(ap.id) if ap else None),
            "review": None if private else review_state(u.id),
            "as_manager": team,
        })
    audit.record(db, caller.id, "hr.team_progress", "department", dept.id, team=dept.name)
    db.commit()
    return {"team": dept.name, "cycle": cycle.code, "label": cycles.label(cycle), "people": people,
            "note": "This list shows workflow status only. Once an employee has submitted, View details opens their full record (you give a reason and the view is logged). Leadership members show their profile only."}


def _stage(ap: SelfAppraisal | None, review: ManagerReview | None) -> str:
    if not ap:
        return "not_started"
    if ap.status != "submitted":
        return "draft"
    if not review:
        return "submitted"
    if review.status != "submitted":
        return "in_review"
    return "acknowledged" if review.acknowledged_at else "reviewed"


def hr_org(db: Session, caller: Caller) -> dict:
    """Organisation chart for HR: structure, job details and cycle stage. Never appraisal text, claims, feedback or ratings.
    Executives get it read-only (21 December 2026) and structure only: no one's appraisal stage or goal count. Every change
    (add, move, remove, import, export, records) stays HR only."""
    if not (caller.user.is_hr or caller.user.is_executive):
        raise HTTPException(403, "HR only")
    structure_only = not caller.user.is_hr
    cycle = current_cycle(db, caller)
    users = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.id)).all()
    names = dict(db.execute(select(Department.id, Department.name)).all())
    goals = dict(db.execute(select(Goal.owner_id, func.count()).where(Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.not_in(NOT_AGREED))
                            .group_by(Goal.owner_id)).all())  # agreed goals only
    aps = {a.employee_id: a for a in db.scalars(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id))}
    reviews = {r.appraisal_id: r for r in db.scalars(select(ManagerReview))}
    reports: dict[int, int] = {}
    for u in users:
        if u.manager_id:
            reports[u.manager_id] = reports.get(u.manager_id, 0) + 1
    people = []
    for u in users:
        ap = aps.get(u.id)
        private = names.get(u.department_id) == "Leadership"  # Leadership: HR sees the profile only, not goals or appraisal stage
        people.append({"id": u.id, "name": u.name, "title": u.title, "department": names.get(u.department_id), "team": u.team,
                       "manager_id": u.manager_id, "location": u.location, "photo": u.photo, "start_date": u.start_date.isoformat() if u.start_date else None,
                       "direct_reports": reports.get(u.id, 0), "goals": None if private or structure_only else goals.get(u.id, 0),
                       "stage": "hidden" if structure_only else "not_shown" if private else _stage(ap, reviews.get(ap.id) if ap else None)})
    by_dept: dict[str, list[dict]] = {}
    for p in people:
        by_dept.setdefault(p["department"], []).append(p)
    departments = []
    for dept_id, name in sorted(names.items()):
        staff = by_dept.get(name, [])
        ids = {p["id"] for p in staff}
        head = next((p for p in staff if p["manager_id"] not in ids), None)  # the person whose manager sits outside the department
        teams: dict[str, list[int]] = {}
        for p in staff:
            if head and p["id"] == head["id"]:
                continue
            teams.setdefault(p["team"] or "Team", []).append(p["id"])
        departments.append({"name": name, "people": len(staff), "head_id": head["id"] if head else None,
                            "reports_to_id": head["manager_id"] if head else None,
                            "teams": [{"name": t, "member_ids": m} for t, m in teams.items()]})
    # Everyone with no manager heads their own chart; the biggest chart is the main one and comes first.
    kids: dict[int, list[int]] = {}
    for p in people:
        if p["manager_id"]:
            kids.setdefault(p["manager_id"], []).append(p["id"])
    size = lambda i: 1 + sum(size(k) for k in kids.get(i, []))  # noqa: E731
    roots = sorted((p["id"] for p in people if p["manager_id"] is None), key=lambda i: -size(i))
    return {"cycle": cycle.code, "root_id": roots[0] if roots else None, "root_ids": roots, "departments": departments, "people": people,
            "read_only": structure_only,
            "note": "Organisation structure only, read-only: only HR can change it." if structure_only else
                    "This chart shows structure and cycle stage. Opening an employee record needs a reason and is logged."}


DEMO_SIGN_IN = {"employee.demo", "manager.demo", "hr.demo", "executive.demo",  # used by the demo sign-in tiles (seed and reorg)
                "amit.demo", "harpreet.demo", "anshul.demo", "prerna.demo", "kaval.demo"}
RECORD_REASONS = {"Appraisal cycle support", "Calibration", "Employee request", "Manager request", "Other HR case"}


def _require_hr(caller: Caller) -> None:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")


def hr_add_person(db: Session, caller: Caller, name: str, title: str, manager_id: int, department: str | None, team: str | None,
                  location: str | None, start_date) -> dict:
    """HR adds a person under a manager. Synthetic demo records only; no Jira account or role flags are set."""
    _require_hr(caller)
    mgr = db.get(User, manager_id)
    if not mgr or not mgr.is_active:
        raise HTTPException(404, "Manager not found")
    name, title = check_input(name).strip(), check_input(title).strip()
    if len(name) < 2 or not title:
        raise HTTPException(422, "Name and job title are required")
    dept_id = mgr.department_id
    if department:
        d = db.scalar(select(Department).where(Department.name == department))
        if not d:
            raise HTTPException(422, "Unknown department")
        dept_id = d.id
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "person"
    username, n = f"{base}.demo", 2
    while db.scalar(select(User).where(User.username == username)):
        username, n = f"{base}{n}.demo", n + 1
    u = User(username=username, name=name, title=title, department_id=dept_id, manager_id=mgr.id, team=(team or mgr.team),
             location=location or mgr.location, start_date=start_date or settings().today, is_active=True)
    db.add(u)
    db.flush()
    audit.record(db, caller.id, "hr.person_add", "user", u.id, name=name, manager_id=mgr.id)
    db.commit()
    return {"id": u.id, "username": username, "name": name, "manager_id": mgr.id}


def _descendants(db: Session, person_id: int) -> set[int]:
    """Everyone below a person in the active reporting tree."""
    rows = db.execute(select(User.id, User.manager_id).where(User.is_active.is_(True))).all()
    kids: dict[int, list[int]] = {}
    for uid, mid in rows:
        if mid:
            kids.setdefault(mid, []).append(uid)
    out, stack = set(), list(kids.get(person_id, []))
    while stack:
        x = stack.pop()
        if x not in out:
            out.add(x)
            stack.extend(kids.get(x, []))
    return out


def hr_move_person(db: Session, caller: Caller, person_id: int, manager_id: int) -> dict:
    """HR moves an existing person under a new manager. They take the new manager's department and team."""
    _require_hr(caller)
    u, mgr = db.get(User, person_id), db.get(User, manager_id)
    if not u or not u.is_active or not mgr or not mgr.is_active:
        raise HTTPException(404, "Not found")
    if u.manager_id is None:
        raise HTTPException(409, "The top of the organisation cannot report to anyone")
    if u.id == mgr.id or mgr.id in _descendants(db, u.id):
        raise HTTPException(409, f"{u.name} cannot report to {mgr.name}: that would create a reporting loop")
    if u.manager_id == mgr.id:
        raise HTTPException(409, f"{u.name} already reports to {mgr.name}")
    old = db.get(User, u.manager_id)
    u.manager_id, u.department_id, u.team = mgr.id, mgr.department_id, mgr.team or u.team
    audit.record(db, caller.id, "hr.person_move", "user", u.id, name=u.name, from_manager=old.name if old else None, to_manager=mgr.name)
    db.commit()
    return {"moved": u.id, "from_manager_id": old.id if old else None, "to_manager_id": mgr.id}


def hr_remove_person(db: Session, caller: Caller, person_id: int, new_manager_id: int | None = None) -> dict:
    """HR removes a person from the organisation. Soft delete: records and audit history stay.

    Their direct reports move to `new_manager_id`, or to the removed person's own manager when none is given.
    If the new manager is one of the direct reports, that person takes the removed person's place and the others report to them.
    """
    _require_hr(caller)
    u = db.get(User, person_id)
    if not u or not u.is_active:
        raise HTTPException(404, "Not found")
    if u.manager_id is None:
        raise HTTPException(409, "The top of the organisation cannot be removed")
    if u.username in DEMO_SIGN_IN or u.id == caller.id:
        raise HTTPException(409, "This account is used for the demo sign-in and cannot be removed")
    reports = db.scalars(select(User).where(User.manager_id == u.id, User.is_active.is_(True))).all()
    target = u.manager_id if new_manager_id is None else new_manager_id
    if new_manager_id is not None:
        mgr = db.get(User, new_manager_id)
        if not mgr or not mgr.is_active:
            raise HTTPException(422, "Choose an active person as the new manager")
        below = _descendants(db, u.id) - {r.id for r in reports}
        if mgr.id == u.id or mgr.id in below:
            raise HTTPException(422, f"{mgr.name} cannot take over: they report into {u.name}'s team")
    for r in reports:
        if r.id == target:
            r.manager_id = u.manager_id  # the promoted report takes the removed person's place
        else:
            r.manager_id = target
    u.is_active = False
    new_mgr = db.get(User, target)
    audit.record(db, caller.id, "hr.person_remove", "user", u.id, name=u.name, reports_moved_to=new_mgr.name if new_mgr else None,
                 reports=len(reports))
    db.commit()
    return {"removed": u.id, "reports_moved": len(reports), "new_manager_id": target}


def hr_record(db: Session, caller: Caller, person_id: int, reason: str) -> dict:
    """An employee's full appraisal record for HR work. Every opening is audit-logged with its reason."""
    _require_hr(caller)
    if reason not in RECORD_REASONS:
        raise HTTPException(422, f"Choose a reason: {sorted(RECORD_REASONS)}")
    u = db.get(User, person_id)
    if not u or not u.is_active:
        raise HTTPException(404, "Not found")
    cycle = current_cycle(db, caller)
    mgr = db.get(User, u.manager_id) if u.manager_id else None
    if is_leadership(db, u.id):
        # Leadership: HR sees the profile only. Goals, evidence, appraisals and ratings stay out of HR's view.
        dept = db.get(Department, u.department_id)
        audit.record(db, caller.id, "hr.record_view", "user", u.id, reason=reason, profile_only=True)
        db.commit()
        return {"person": {"id": u.id, "name": u.name, "title": u.title, "manager": mgr.name if mgr else None,
                           "department": dept.name if dept else None, "location": u.location,
                           "start_date": u.start_date.isoformat() if u.start_date else None},
                "cycle": cycle.code, "reason": reason, "profile_only": True, "goals": [], "appraisal": None, "review": None,
                "note": "Leadership team: HR sees the profile only. Goals, evidence, appraisals and ratings are not shown. This view is logged."}
    goals = db.scalars(select(Goal).where(Goal.owner_id == u.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed").order_by(Goal.id)).all()
    out_goals = []
    for g in goals:
        ev = goal_evidence(db, caller, g.id)
        summaries = {l.id: l.work_summary for l in db.scalars(select(GoalJiraLink).where(GoalJiraLink.goal_id == g.id))}
        out_goals.append({**ev["goal"], "jira": [{**{k: j.get(k) for k in ("key", "summary", "status", "resolved", "contribution_role", "contribution_roles", "contribution_note", "approval_status", "manager_comment", "effort")},
                                                   "description": summaries.get(j["link_id"])} for j in ev["jira"]]})
    ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == u.id))
    review = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == ap.id)) if ap else None
    audit.record(db, caller.id, "hr.record_view", "user", u.id, reason=reason)
    db.commit()
    return {
        "person": {"id": u.id, "name": u.name, "title": u.title, "manager": mgr.name if mgr else None},
        "cycle": cycle.code, "reason": reason, "profile_only": False, "goals": out_goals,
        "appraisal": appraisal_out(db, ap) if ap else None,
        "review": {"status": review.status, "feedback": review.feedback, "rating": review.rating,
                   "submitted_at": review.submitted_at.isoformat() if review.submitted_at else None,
                   "acknowledged": bool(review.acknowledged_at)} if review else None,
        "note": "Opened for HR work. This view is logged with your reason. Ratings are entered by managers; the AI never rates.",
    }


HR_DOCS = Path(__file__).resolve().parent.parent / "data" / "hr_docs"
_DOC_SLUG = re.compile(r"^[a-z0-9-]{1,80}$")


def _read_doc(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        head, body = text[3:].split("\n---", 1)
        for line in head.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return {"slug": path.stem, "title": meta.get("title", path.stem), "category": meta.get("category", ""),
            "updated": meta.get("updated"), "summary": meta.get("summary", ""), "body": body.strip()}


def hr_documents(db: Session, caller: Caller) -> list[dict]:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    return [{k: v for k, v in _read_doc(p).items() if k != "body"} for p in sorted(HR_DOCS.glob("*.md"))]


def hr_document(db: Session, caller: Caller, slug: str) -> dict:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    path = HR_DOCS / f"{slug}.md"
    if not _DOC_SLUG.match(slug) or not path.is_file():  # slug pattern blocks path traversal
        raise HTTPException(404, "Not found")
    return _read_doc(path)


def _hr_query(text: str) -> str:
    try:
        return check_input(text)
    except ValueError as e:
        raise HTTPException(422, str(e))


def _hr_hit(s, score: float, query: str, extra: list[str] | None = None) -> dict:
    from . import hr_library
    return {"id": s.id, "slug": s.slug, "title": s.title, "category": s.category, "section": s.section,
            "snippet": hr_library.snippet(s.text, query, extra=extra), "score": score}


def hr_documents_search(db: Session, caller: Caller, q: str) -> dict:
    """Keyword search (BM25) over every section of the HR documents, widened by the search skill's meaning groups.
    No AI; HR only."""
    from . import hr_library
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    q = _hr_query(q)
    hits, also = hr_library.retrieve(q, 8)
    return {"query": q, "also_searched": also, "highlight": hr_library.highlight_words(q, also["guide"]),
            "results": [_hr_hit(s, score, q, also["guide"]) for s, score in hits]}


def hr_documents_ask(db: Session, caller: Caller, question: str, provider: Provider) -> dict:
    """RAG answer from the HR documents only: the best sections are found in code, the AI answers from them with a citation
    on every part (checked in code). If the AI is unavailable, the matching sections are still returned (fixed-rule fallback)."""
    from . import hr_library
    from .ai import hr_docs
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    question = _hr_query(question)
    hits, also = hr_library.retrieve(question, 5)  # the question's words plus the search skill's meaning groups
    if len(hits) < 2:  # still too little: the AI reads the search skill and suggests keywords (only used to search)
        try:
            keywords = hr_docs.expand_query(provider, question)
        except hr_docs.HrDocsFailed:
            keywords = []
        if keywords:
            hits, also = hr_library.retrieve(question, 5, ai_keywords=keywords)
    extra = also["guide"] + also["ai"]
    passages = [{"id": s.id, "title": s.title, "section": s.section, "text": s.text} for s, _ in hits]
    note = None
    try:
        result = hr_docs.answer(provider, question, passages)
    except hr_docs.HrDocsFailed:
        result, note = None, "The AI answer is unavailable right now. These are the matching sections of the HR documents."
    audit.record(db, caller.id, "hr.docs_ask", "user", caller.id, provider=provider.name, passages=len(passages),
                 basis=result["basis"] if result else "unavailable")  # the question itself is not logged
    db.commit()
    by_id = {s.id: s for s, _ in hits}
    answer = None if result is None else {
        "in_documents": result["in_documents"], "basis": result["basis"],
        "parts": [{"text": p["text"], "sources": [{"id": x, "slug": by_id[x].slug, "title": by_id[x].title, "section": by_id[x].section}
                                                  for x in p["sources"]]} for p in result["parts"]]}
    return {"question": question, "answer": answer, "results": [_hr_hit(s, score, question, extra) for s, score in hits], "note": note,
            "also_searched": also, "highlight": hr_library.highlight_words(question, extra)}


def exec_overview(db: Session, caller: Caller) -> dict:
    """Company-level counts for senior management: never a rating, a ranking or an employee's name. Every team shows its
    counts (decided 21 December 2026); managers are named only in the managers-only drill-downs below."""
    if not caller.user.is_executive:
        raise HTTPException(403, "Executives only")
    cycle = current_cycle(db, caller)
    workflow = hr_dashboard_counts(db, cycle, hide_small=False)
    active = select(User.id).where(User.is_active.is_(True))
    goals = db.scalars(select(Goal).where(Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.owner_id.in_(active),
                                          Goal.status.not_in(NOT_AGREED))).all()  # agreed goals only
    evidenced = set(db.scalars(select(GoalJiraLink.goal_id)).all())
    dept_of = dict(db.execute(select(User.id, User.department_id)).all())
    names = dict(db.execute(select(Department.id, Department.name)).all())

    status = {"active": 0, "at_risk": 0, "completed": 0}
    categories: dict[str, int] = {}
    by_dept: dict[int, dict] = {}
    for g in goals:
        status[g.status] = status.get(g.status, 0) + 1
        categories[g.category] = categories.get(g.category, 0) + 1
        d = by_dept.setdefault(dept_of.get(g.owner_id), {"goals": 0, "at_risk": 0, "evidenced": 0})
        d["goals"] += 1
        d["at_risk"] += g.status == "at_risk"
        d["evidenced"] += g.id in evidenced
    teams = []
    for t in workflow["teams"]:
        dept_id = next(k for k, v in names.items() if v == t["team"])
        if t["hidden"]:
            teams.append({"team": t["team"], "people": t["people"], "hidden": True})
            continue
        d = by_dept.get(dept_id, {"goals": 0, "at_risk": 0, "evidenced": 0})
        teams.append({**t, "goals": d["goals"], "at_risk": d["at_risk"], "evidenced": d["evidenced"]})
    return {
        "cycle": cycle.code, "is_open": workflow["is_open"], "window_open": workflow["window_open"], "window_close": cycle.window_close.isoformat(),
        "totals": workflow["totals"],
        "goals": {"total": len(goals), "evidenced": sum(1 for g in goals if g.id in evidenced), "status": status,
                  "categories": sorted(({"category": k, "goals": v} for k, v in categories.items()), key=lambda x: -x["goals"])},
        "teams": teams,
        "note": "Company-level counts: no employee names, ratings or rankings. Click a cycle step to see which managers are behind on it, "
                "or a team to see its managers.",
    }


def _manager_stats(db: Session, cycle: ReviewCycle) -> tuple[dict, dict, dict]:
    """For every active person with direct reports: counts over those reports' goals, self-appraisals and reviews.
    Returns (stats by manager id, users by id, department names)."""
    everyone = db.scalars(select(User).where(User.is_active.is_(True))).all()
    by_id = {u.id: u for u in everyone}
    names = dict(db.execute(select(Department.id, Department.name)).all())
    aps = {a.employee_id: a for a in db.scalars(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id))}
    reviews = {r.appraisal_id: r for r in db.scalars(select(ManagerReview))}
    goal_cycles = cycles.goal_cycle_ids(db, cycle)
    agreed = set(db.scalars(select(Goal.owner_id).where(Goal.cycle_id.in_(goal_cycles), Goal.status.not_in(NOT_AGREED))).all())
    waiting = dict(db.execute(select(Goal.owner_id, func.count()).where(Goal.cycle_id.in_(goal_cycles), Goal.status.in_(NOT_AGREED),
                                                                         func.coalesce(Goal.awaiting, "manager") == "manager")
                              .group_by(Goal.owner_id)).all())
    stats: dict[int, dict] = {}
    for u in everyone:
        if not u.manager_id or u.manager_id not in by_id:
            continue
        st = stats.setdefault(u.manager_id, {"reports": 0, "without_agreed_goals": 0, "goals_to_agree": 0, "not_started": 0, "draft": 0,
                                             "submitted": 0, "reviews_pending": 0, "reviews_done": 0, "not_acknowledged": 0, "acknowledged": 0})
        st["reports"] += 1
        st["without_agreed_goals"] += u.id not in agreed
        st["goals_to_agree"] += waiting.get(u.id, 0)
        ap = aps.get(u.id)
        stage = _stage(ap, reviews.get(ap.id) if ap else None)
        if stage in ("not_started", "draft"):
            st[stage] += 1
            continue
        st["submitted"] += 1
        if stage in ("submitted", "in_review"):
            st["reviews_pending"] += 1
        else:
            st["reviews_done"] += 1
            st["acknowledged" if stage == "acknowledged" else "not_acknowledged"] += 1
    return stats, by_id, names


# step -> (label, what counts as "behind" for a manager's direct reports)
EXEC_STEPS = {
    "in_cycle": ("In the cycle", lambda s: s["without_agreed_goals"]),
    "submitted": ("Self-appraisals submitted", lambda s: s["not_started"] + s["draft"]),
    "reviewed": ("Manager reviews done", lambda s: s["reviews_pending"]),
    "acknowledged": ("Acknowledged by the employee", lambda s: s["not_acknowledged"]),
}


def _manager_row(uid: int, st: dict, by_id: dict, names: dict) -> dict:
    u = by_id[uid]
    return {"id": u.id, "name": u.name, "title": u.title, "department": names.get(u.department_id), **st}


def exec_step_managers(db: Session, caller: Caller, step: str) -> dict:
    """Managers behind on one cycle step, for senior management: each manager with how many of their direct reports are not
    past that step. Managers only: employees are never named, and there is no appraisal text, feedback or rating."""
    if not caller.user.is_executive:
        raise HTTPException(403, "Executives only")
    if step not in EXEC_STEPS:
        raise HTTPException(404, "Unknown step")
    label, behind = EXEC_STEPS[step]
    cycle = current_cycle(db, caller)
    stats, by_id, names = _manager_stats(db, cycle)
    rows = [{**_manager_row(uid, st, by_id, names), "behind": behind(st)} for uid, st in stats.items() if behind(st) > 0]
    rows.sort(key=lambda r: (-r["behind"], r["name"]))
    audit.record(db, caller.id, "exec.step_managers", "cycle", cycle.id, step=step, managers=len(rows))
    db.commit()
    return {"step": step, "label": label, "cycle": cycle.code, "managers": rows,
            "note": "Managers only, with counts over their direct reports. Employees are not named."}


def exec_team_managers(db: Session, caller: Caller, department_id: int) -> dict:
    """One team's managers as a tree, for senior management: each manager with counts over their direct reports.
    Managers only: employees are never named."""
    if not caller.user.is_executive:
        raise HTTPException(403, "Executives only")
    dept = db.get(Department, department_id)
    if not dept:
        raise HTTPException(404, "Not found")
    cycle = current_cycle(db, caller)
    stats, by_id, names = _manager_stats(db, cycle)
    in_team = {uid for uid in stats if by_id[uid].department_id == dept.id}

    def parent(uid: int) -> int | None:  # the nearest manager above who is also a manager in this team
        m = by_id[uid].manager_id
        while m and m in by_id:
            if m in in_team:
                return m
            m = by_id[m].manager_id
        return None
    rows = []
    for uid in sorted(in_team, key=lambda i: by_id[i].name):
        boss = by_id.get(by_id[uid].manager_id) if by_id[uid].manager_id else None
        rows.append({**_manager_row(uid, stats[uid], by_id, names), "parent_id": parent(uid),
                     "reports_to": boss.name if boss and parent(uid) is None else None})
    people = db.scalar(select(func.count()).select_from(User).where(User.department_id == dept.id, User.is_active.is_(True))) or 0
    audit.record(db, caller.id, "exec.team_managers", "department", dept.id, team=dept.name)
    db.commit()
    return {"team": dept.name, "people": people, "cycle": cycle.code, "managers": rows,
            "note": "Managers only, with counts over their direct reports (who may sit in other teams). Employees are not named."}
