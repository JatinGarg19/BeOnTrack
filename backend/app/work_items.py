"""Self-appraisal step 1, "Describe your work": a 1-2 line description of each Jira issue linked to the employee's agreed goals.

The AI (or fixed rules when it is unavailable) drafts each description; the employee edits it. Descriptions are the
employee's own records: only the owner sees and edits them here, and they lock when the self-appraisal is submitted.
Issues flagged for instruction-like text are listed but never sent to the AI.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, cycles
from .ai import work_summary
from .ai.guards import check_input
from .ai.provider import ModelRefused, ModelUnavailable, Provider
from .goal_types import NOT_AGREED, link_roles
from .models import Goal, GoalJiraLink, JiraIssueSnapshot, SelfAppraisal
from .security import Caller


def _rows(db: Session, caller: Caller):
    from .services import _ensure_goals, current_cycle
    _ensure_goals(db, caller)
    cycle = current_cycle(db, caller)
    rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot, Goal)
                      .join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                      .join(Goal, GoalJiraLink.goal_id == Goal.id)
                      .where(Goal.owner_id == caller.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.not_in(NOT_AGREED),
                            GoalJiraLink.approval_status != "rejected")  # a rejected link is not evidence
                      .order_by(Goal.id, JiraIssueSnapshot.issue_key)).all()
    return cycle, rows


def _locked(db: Session, caller: Caller, cycle) -> bool:
    ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
    return bool(ap and ap.status == "submitted")


def _item_out(link: GoalJiraLink, snap: JiraIssueSnapshot, goal: Goal) -> dict:
    f = snap.fields
    return {"link_id": link.id, "goal_id": goal.id, "goal": goal.title, "category": goal.category, "key": snap.issue_key,
            "summary": f.get("summary", ""), "issue_type": f.get("issue_type"), "status": f.get("status"), "resolved": f.get("resolved"),
            "contribution_role": link.contribution_role, "contribution_roles": link_roles(link), "contribution_note": link.contribution_note or "",
            "description": link.work_summary, "source": link.work_summary_source, "flagged": bool(snap.flagged_reason),
            "approval_status": link.approval_status or "pending", "manager_comment": link.manager_comment}


def list_items(db: Session, caller: Caller) -> dict:
    from .services import effort_levels
    cycle, rows = _rows(db, caller)
    scores = effort_levels(db, caller.user, cycles.goal_cycle_ids(db, cycle))
    return {"locked": _locked(db, caller, cycle), "items": [{**_item_out(link, snap, goal), **scores.get(link.id, {})} for link, snap, goal in rows]}


def _model_input(link: GoalJiraLink, snap: JiraIssueSnapshot, goal: Goal) -> dict:
    """Only allowlisted snapshot fields and the employee's own role and note; never the raw Jira description."""
    f = snap.fields
    return {"ref": f"jira:{snap.issue_key}", "key": snap.issue_key, "summary": f.get("summary", ""), "issue_type": f.get("issue_type"),
            "status": f.get("status"), "resolved": f.get("resolved"), "goal": goal.title,
            "contribution_role": link.contribution_role, "contribution_roles": link_roles(link), "contribution_note": link.contribution_note or "",
            "comments": [{"author": c.get("author", ""), "text": c.get("text", "")} for c in (f.get("comments") or [])[-3:]]}


def describe(db: Session, caller: Caller, provider: Provider, link_ids: list[int] | None = None) -> dict:
    """Drafts descriptions. With no link_ids: every item without one yet. With link_ids: those items, replacing their text
    (the employee asked for a rewrite). Flagged issues are skipped."""
    cycle, rows = _rows(db, caller)
    if _locked(db, caller, cycle):
        raise HTTPException(409, "Your self-appraisal is submitted, so its descriptions are locked.")
    if link_ids is not None:
        wanted = set(link_ids)
        unknown = wanted - {link.id for link, _, _ in rows}
        if unknown:
            raise HTTPException(404, "Not found")
        targets = [r for r in rows if r[0].id in wanted]
    else:
        targets = [r for r in rows if not r[0].work_summary]
    targets = [r for r in targets if not r[1].flagged_reason]
    note = None
    if targets:
        inputs = [_model_input(*r) for r in targets]
        try:
            results = work_summary.describe(provider, inputs)
        except (ModelUnavailable, ModelRefused, work_summary.SummaryFailed):
            results = [{"ref": i["ref"], "text": work_summary.fallback(i), "source": "rules"} for i in inputs]
            note = "The AI was unavailable, so these descriptions come from fixed rules. Edit them as you like."
        by_ref = {r["ref"]: r for r in results}
        for (link, snap, _goal), item in zip(targets, inputs):
            r = by_ref[item["ref"]]
            link.work_summary, link.work_summary_source = r["text"], r["source"]
        audit.record(db, caller.id, "appraisal.describe_work", "user", caller.id, provider=provider.name, count=len(targets),
                     from_ai=sum(r["source"] == "ai" for r in results))
        db.commit()
    out = list_items(db, caller)
    out["described"] = len(targets)
    out["note"] = note
    return out


def save(db: Session, caller: Caller, link_id: int, text: str) -> dict:
    """The employee's own wording; an empty text clears the description."""
    cycle, rows = _rows(db, caller)
    row = next((r for r in rows if r[0].id == link_id), None)
    if row is None:
        raise HTTPException(404, "Not found")
    if _locked(db, caller, cycle):
        raise HTTPException(409, "Your self-appraisal is submitted, so its descriptions are locked.")
    link, snap, goal = row
    text = (text or "").strip()
    if text:
        try:
            text = check_input(text)
        except ValueError as e:
            raise HTTPException(422, str(e))
        if len(text) > work_summary.MAX_CHARS:
            raise HTTPException(422, f"Keep the description to {work_summary.MAX_CHARS} characters (1-2 lines).")
    link.work_summary, link.work_summary_source = (text, "employee") if text else (None, None)
    audit.record(db, caller.id, "appraisal.edit_work_description", "goal_jira_link", link.id, issue_key=snap.issue_key)
    db.commit()
    return _item_out(link, snap, goal)
