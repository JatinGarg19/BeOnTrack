"""Which review cycle the app shows, and HR's quarterly / yearly cycle switch.

Every screen (goals, Jira evidence, self-appraisal, reminders, team reviews, HR and executive figures) works on one cycle.
For a signed-in person it is, in this order:
  1. their own choice, if they are HR and used "Apply to self";
  2. the cycle HR applied to everyone with "Apply to all";
  3. the open quarterly cycle (the default).
"Apply to all" also clears everyone's own choice, so every login really does see the same cycle afterwards.

A cycle is open from its start until its self-appraisal window closes. Goals, evidence and self-appraisals change only in an
open cycle; a past cycle can be viewed but not changed. Manager reviews and acknowledgements are not blocked, because they are
finished after the window closes.
"""
from datetime import date

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import audit, clock
from .config import settings
from .models import ActiveCycleChoice, ReviewCycle, User

QUARTERLY, ANNUAL = "QUARTERLY", "ANNUAL"
YEARS_BACK = 2  # the yearly list shows the current year and the two before it


def label(cycle: ReviewCycle) -> str:
    """'Q4-2026' -> 'Q4 2026', 'FY-2025' -> 'FY 2025'."""
    return cycle.code.replace("-", " ")


def is_open(cycle: ReviewCycle, today: date | None = None) -> bool:
    today = today or settings().today
    return cycle.start_date <= today <= cycle.window_close


def require_open(cycle: ReviewCycle) -> None:
    """Writes to goals, evidence and self-appraisals call this with the cycle the record belongs to."""
    if not is_open(cycle):
        raise HTTPException(409, f"{label(cycle)} is closed: you can view it, but it can no longer be changed. "
                                 "HR can switch the app back to the open cycle.")


def require_open_id(db: Session, cycle_id: int) -> None:
    require_open(db.get(ReviewCycle, cycle_id))


def goal_cycle_ids(db: Session, cycle: ReviewCycle) -> list[int]:
    """The cycles whose goals, Jira links and evidence this cycle shows. A quarter shows its own; a year rolls up the quarters inside it
    (goals are set per quarter, so the yearly view would otherwise be empty). Appraisals and reviews stay per cycle."""
    if cycle.cycle_type != ANNUAL:
        return [cycle.id]
    inside = db.scalars(select(ReviewCycle.id).where(ReviewCycle.cycle_type == QUARTERLY, ReviewCycle.start_date >= cycle.start_date,
                                                    ReviewCycle.end_date <= cycle.end_date)).all()
    return [cycle.id, *inside]


def default_cycle(db: Session) -> ReviewCycle:
    """The open quarterly cycle: what everyone sees until HR chooses another."""
    today = settings().today
    cycle = db.scalars(select(ReviewCycle).where(ReviewCycle.cycle_type == QUARTERLY, ReviewCycle.start_date <= today,
                                                 ReviewCycle.window_close >= today).order_by(ReviewCycle.start_date.desc())).first()
    if not cycle:
        raise HTTPException(404, "No open review cycle")
    return cycle


def _everyone(db: Session) -> ActiveCycleChoice | None:
    return db.scalar(select(ActiveCycleChoice).where(ActiveCycleChoice.user_id.is_(None)))


def _own(db: Session, user_id: int) -> ActiveCycleChoice | None:
    return db.scalar(select(ActiveCycleChoice).where(ActiveCycleChoice.user_id == user_id))


def _resolve(db: Session, user_id: int | None) -> tuple[ReviewCycle, str, ActiveCycleChoice | None]:
    """(cycle, source, the choice row it came from). source: self | everyone | default."""
    if user_id is not None:
        own = _own(db, user_id)
        if own and (c := db.get(ReviewCycle, own.cycle_id)):
            return c, "self", own
    every = _everyone(db)
    if every and (c := db.get(ReviewCycle, every.cycle_id)):
        return c, "everyone", every
    return default_cycle(db), "default", None


def active_cycle(db: Session, user_id: int | None = None) -> ReviewCycle:
    return _resolve(db, user_id)[0]


def options(db: Session) -> dict:
    """What HR can choose: this year's quarters, and this year's annual cycle plus the two before it."""
    year = settings().today.year
    quarters = db.scalars(select(ReviewCycle).where(ReviewCycle.cycle_type == QUARTERLY,
                                                    func.extract("year", ReviewCycle.start_date) == year)
                          .order_by(ReviewCycle.start_date)).all()
    years = db.scalars(select(ReviewCycle).where(ReviewCycle.cycle_type == ANNUAL,
                                                 func.extract("year", ReviewCycle.start_date).between(year - YEARS_BACK, year))
                       .order_by(ReviewCycle.start_date.desc())).all()
    return {"quarterly": [_option(c) for c in quarters], "yearly": [_option(c) for c in years]}


def _option(c: ReviewCycle) -> dict:
    return {"code": c.code, "label": label(c), "type": c.cycle_type, "start": c.start_date.isoformat(), "end": c.end_date.isoformat(),
            "window_open": c.window_open.isoformat(), "window_close": c.window_close.isoformat(), "is_open": is_open(c)}


def _name(db: Session, user_id: int | None) -> str | None:
    u = db.get(User, user_id) if user_id else None
    return u.name if u else None


def state(db: Session, user_id: int) -> dict:
    """The person's cycle, where it comes from, and the choice for everyone (for the HR switch and the app banner)."""
    cycle, source, row = _resolve(db, user_id)
    every = _everyone(db)
    every_cycle = db.get(ReviewCycle, every.cycle_id) if every else None
    return {"code": cycle.code, "label": label(cycle), "type": cycle.cycle_type, "is_open": is_open(cycle), "source": source,
            "set_by": _name(db, row.set_by) if row else None, "set_at": row.set_at.isoformat() if row else None,
            "default_code": default_cycle(db).code,
            "everyone": {"code": every_cycle.code, "label": label(every_cycle), "set_by": _name(db, every.set_by),
                         "set_at": every.set_at.isoformat()} if every_cycle else None}


def apply(db: Session, user: User, code: str, scope: str) -> dict:
    """HR only. scope 'self' changes the HR person's own view; 'all' changes the cycle for every login."""
    if not user.is_hr:
        raise HTTPException(403, "HR only")
    if scope not in ("self", "all"):
        raise HTTPException(422, "scope must be self or all")
    allowed = {o["code"] for kind in options(db).values() for o in kind}
    cycle = db.scalar(select(ReviewCycle).where(ReviewCycle.code == code))
    if not cycle or code not in allowed:
        raise HTTPException(422, "Choose one of the listed cycles")
    now = clock.now()
    if scope == "self":
        own = _own(db, user.id)
        everyone_cycle, _, _ = _resolve(db, None)
        if cycle.id == everyone_cycle.id:  # same as everyone else: no personal choice needed
            if own:
                db.delete(own)
        elif own:
            own.cycle_id, own.set_by, own.set_at = cycle.id, user.id, now
        else:
            db.add(ActiveCycleChoice(user_id=user.id, cycle_id=cycle.id, set_by=user.id, set_at=now))
        audit.record(db, user.id, "cycle.apply_self", "review_cycle", cycle.id, code=cycle.code)
    else:
        every = _everyone(db)
        previous = db.get(ReviewCycle, every.cycle_id).code if every else default_cycle(db).code
        if cycle.id == default_cycle(db).id:  # back to the open quarter: drop the choice, so the app follows the calendar again
            if every:
                db.delete(every)
        elif every:
            every.cycle_id, every.set_by, every.set_at = cycle.id, user.id, now
        else:
            db.add(ActiveCycleChoice(user_id=None, cycle_id=cycle.id, set_by=user.id, set_at=now))
        cleared = db.execute(delete(ActiveCycleChoice).where(ActiveCycleChoice.user_id.is_not(None))).rowcount or 0
        audit.record(db, user.id, "cycle.apply_all", "review_cycle", cycle.id, code=cycle.code, previous=previous,
                     own_choices_cleared=cleared)
    db.commit()
    return state(db, user.id)
