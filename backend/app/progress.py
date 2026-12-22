"""Goal progress: target vs actual.

A goal can carry a measurable target agreed with the manager: what is measured, a baseline, a target and an optional unit.
The employee records actual values; progress % = (actual - baseline) / (target - baseline), clamped to 0-100.
"Lower is better" targets work the same way (baseline 120 min, target 60 min).

Progress is the employee's own measurement against an agreed target. It is shown to the employee, their manager and HR,
and it is never turned into a rating by the app or the AI.
"""
import math

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock, cycles
from .ai.guards import check_input
from .models import Goal, GoalProgress, User
from .security import Caller, own_goal, visible_goal

UPDATABLE = {"active", "at_risk"}                 # completed and closed goals keep their last value
TARGET_EDITABLE_BY_OWNER = {"draft", "pending_approval"}  # after agreement only the manager changes the target
MAX_ABS = 1e9


def _num(v: float) -> float:
    return int(v) if float(v).is_integer() else round(v, 2)


def metric_out(goal: Goal) -> dict | None:
    if goal.metric_target is None or goal.metric_start is None or goal.metric_target == goal.metric_start:
        return None
    current = goal.metric_current if goal.metric_current is not None else goal.metric_start
    raw = 100 * (current - goal.metric_start) / (goal.metric_target - goal.metric_start)
    return {"label": goal.metric_label or "Progress", "unit": goal.metric_unit or "",
            "start": _num(goal.metric_start), "target": _num(goal.metric_target), "current": _num(current),
            "recorded": goal.metric_current is not None,
            "pct": max(0, min(100, round(raw))), "exceeded": raw > 100,
            "direction": "down" if goal.metric_target < goal.metric_start else "up",
            "updated_at": goal.metric_updated_at.isoformat() if goal.metric_updated_at else None}


def _finite(value, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{name} must be a number")
    if not math.isfinite(v) or abs(v) > MAX_ABS:
        raise HTTPException(422, f"{name} must be a normal number")
    return v


def history(db: Session, caller: Caller, goal_id: int) -> dict:
    """Owner, their manager and HR (the same people who can see the goal)."""
    goal = visible_goal(db, caller, goal_id)
    rows = db.execute(select(GoalProgress, User.name).join(User, User.id == GoalProgress.recorded_by)
                      .where(GoalProgress.goal_id == goal.id).order_by(GoalProgress.recorded_at, GoalProgress.id)).all()
    return {"goal_id": goal.id, "metric": metric_out(goal),
            "history": [{"value": _num(p.value), "note": p.note, "by": name, "at": p.recorded_at.isoformat()} for p, name in rows]}


def record(db: Session, caller: Caller, goal_id: int, value, note: str) -> dict:
    """The goal owner records the latest actual value."""
    goal = own_goal(db, caller, goal_id)
    cycles.require_open_id(db, goal.cycle_id)
    if goal.metric_target is None or goal.metric_start is None:
        raise HTTPException(409, "This goal has no measurable target yet. Ask your manager to agree one.")
    if goal.status not in UPDATABLE:
        raise HTTPException(409, f"This goal is {goal.status.replace('_', ' ')}; its progress can no longer change.")
    v = _finite(value, "The actual value")
    note = check_input(note.strip()) if note and note.strip() else ""
    if len(note) > 280:
        raise HTTPException(422, "Keep the note under 280 characters")
    previous = goal.metric_current
    now = clock.now()
    db.add(GoalProgress(goal_id=goal.id, value=v, note=note, recorded_by=caller.id, recorded_at=now))
    goal.metric_current, goal.metric_updated_at = v, now
    out = metric_out(goal)
    audit.record(db, caller.id, "goal.progress", "goal", goal.id, value=_num(v),
                 previous=_num(previous) if previous is not None else None, unit=goal.metric_unit or "", pct=out["pct"] if out else None)
    db.commit()
    return history(db, caller, goal.id)


def set_target(db: Session, caller: Caller, goal_id: int, label: str, unit: str, start, target) -> dict:
    """The manager agrees or changes a target; the owner may set one only before the goal is agreed."""
    goal = visible_goal(db, caller, goal_id)
    is_manager = goal.owner_id in caller.report_ids
    if not is_manager and not (goal.owner_id == caller.id and goal.status in TARGET_EDITABLE_BY_OWNER):
        raise HTTPException(403, "Only the manager can change an agreed target")
    cycles.require_open_id(db, goal.cycle_id)
    label = check_input((label or "").strip())
    unit = (unit or "").strip()
    if not 2 <= len(label) <= 80:
        raise HTTPException(422, "Describe what is measured in 2 to 80 characters")
    if len(unit) > 12:
        raise HTTPException(422, "Keep the unit under 12 characters, e.g. %, min, days")
    s, t = _finite(start, "The baseline"), _finite(target, "The target")
    if s == t:
        raise HTTPException(422, "The target must differ from the baseline")
    before = {"label": goal.metric_label, "start": goal.metric_start, "target": goal.metric_target}
    goal.metric_label, goal.metric_unit, goal.metric_start, goal.metric_target = label, unit or None, s, t
    audit.record(db, caller.id, "goal.target", "goal", goal.id, label=label, start=_num(s), target=_num(t), unit=unit,
                 before=before if before["target"] is not None else None)
    db.commit()
    return {"goal_id": goal.id, "metric": metric_out(goal)}


def report_goals(db: Session, caller: Caller, user_id: int) -> dict:
    """A manager's view of one direct report's current goals, with progress (assigned reports only)."""
    from .services import _goal_out, current_cycle  # local import: services imports this module
    if user_id not in caller.report_ids:
        raise HTTPException(404, "Not found")
    u = db.get(User, user_id)
    cycle = current_cycle(db, caller)
    goals = db.scalars(select(Goal).where(Goal.owner_id == user_id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed").order_by(Goal.id)).all()
    from .models import SelfAppraisal
    submitted = db.scalar(select(SelfAppraisal.id).where(SelfAppraisal.employee_id == u.id, SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.status == "submitted")) is not None
    return {"user_id": u.id, "name": u.name, "goals": [_goal_out(db, g) for g in goals], "appraisal_submitted": submitted}
