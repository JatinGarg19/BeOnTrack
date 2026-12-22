"""Profile changes through HR approval.

An employee asks to change their own name, job title, location, work phone or photo. Nothing changes until HR approves,
changes and approves, or rejects the request. Every step is audit-logged.
HR people update their own profile directly (status "applied", decided 21 December 2026): the change is still recorded
as a request, with before and after values, and audit-logged as profile.self_applied.
"""
import base64
import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .ai.guards import check_input
from .models import Department, ProfileRequest, User
from .security import Caller

FIELDS = ("name", "title", "location", "phone", "photo")
LABELS = {"name": "Name", "title": "Job title", "location": "Location", "phone": "Work phone", "photo": "Photo"}
MAX_PHOTO_BYTES = 300_000
_PHONE = re.compile(r"^[+0-9 ()-]{6,30}$")
_PHOTO = re.compile(r"^data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)$")
_MAGIC = {"png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff", "webp": b"RIFF"}


def _clean(values: dict) -> dict:
    """Validates requested values. Empty photo means "remove my photo"; other empty fields are ignored."""
    out = {}
    for key in FIELDS:
        if key not in values or values[key] is None:
            continue
        v = values[key]
        if not isinstance(v, str):
            raise HTTPException(422, f"{LABELS[key]} must be text")
        v = v.strip()
        if key == "photo":
            if v == "":
                out["photo"] = ""
                continue
            m = _PHOTO.match(v)
            if not m:
                raise HTTPException(422, "Photo must be a PNG, JPEG or WebP image")
            raw = base64.b64decode(m.group(2), validate=True)
            if len(raw) > MAX_PHOTO_BYTES or not raw.startswith(_MAGIC[m.group(1)]):
                raise HTTPException(422, f"Photo must be a real {m.group(1).upper()} image under {MAX_PHOTO_BYTES // 1000} KB")
            out["photo"] = v
            continue
        if not v:
            continue
        v = check_input(v)
        if key == "name" and not (2 <= len(v) <= 80):
            raise HTTPException(422, "Name must be 2 to 80 characters")
        if key == "title" and len(v) > 120 or key == "location" and len(v) > 80:
            raise HTTPException(422, f"{LABELS[key]} is too long")
        if key == "phone" and not _PHONE.match(v):
            raise HTTPException(422, "Work phone may contain digits, spaces, +, - and brackets only")
        out[key] = v
    return out


def _current(u: User) -> dict:
    return {k: getattr(u, k) or "" for k in FIELDS}


def _out(r: ProfileRequest, db: Session, with_person: bool = False) -> dict:
    d = {"id": r.id, "status": r.status, "requested": r.requested, "previous": r.previous, "applied": r.applied,
         "decision_note": r.decision_note, "created_at": r.created_at.isoformat(),
         "decided_at": r.decided_at.isoformat() if r.decided_at else None}
    if with_person:
        u = db.get(User, r.user_id)
        dept = db.get(Department, u.department_id) if u.department_id else None
        decider = db.get(User, r.decided_by) if r.decided_by else None
        d["person"] = {"id": u.id, "name": u.name, "title": u.title, "department": dept.name if dept else None, "photo": u.photo}
        d["current"] = _current(u)
        d["decided_by"] = decider.name if decider else None
    return d


def my_profile(db: Session, caller: Caller) -> dict:
    u = caller.user
    dept = db.get(Department, u.department_id) if u.department_id else None
    reqs = db.scalars(select(ProfileRequest).where(ProfileRequest.user_id == u.id).order_by(ProfileRequest.id.desc()).limit(5)).all()
    return {"profile": {**_current(u), "department": dept.name if dept else None},
            "pending": next((_out(r, db) for r in reqs if r.status == "pending"), None),
            "recent": [_out(r, db) for r in reqs if r.status != "pending"][:3]}


def submit_request(db: Session, caller: Caller, values: dict) -> dict:
    """Creates (or replaces) the caller's pending request with only the fields that differ from the profile."""
    u = caller.user
    now = _current(u)
    wanted = {k: v for k, v in _clean(values).items() if v != now.get(k)}
    if not wanted:
        raise HTTPException(422, "Nothing to change: the values match your profile")
    pending = db.scalar(select(ProfileRequest).where(ProfileRequest.user_id == u.id, ProfileRequest.status == "pending"))
    if u.is_hr:  # HR updates their own profile directly: no approval step, but the same record and audit trail
        r = pending or ProfileRequest(user_id=u.id)
        if not pending:
            db.add(r)
        r.status, r.requested, r.previous, r.applied = "applied", wanted, {k: now[k] for k in wanted}, wanted
        r.decided_by, r.decided_at, r.created_at = u.id, clock.now(), clock.now()
        r.decision_note = "Applied directly: HR updates their own profile."
        for k, v in wanted.items():
            setattr(u, k, v or None)
        db.flush()
        audit.record(db, caller.id, "profile.self_applied", "profile_request", r.id, fields=sorted(wanted))
        db.commit()
        return _out(r, db)
    if pending:
        pending.requested, pending.previous, pending.created_at = wanted, {k: now[k] for k in wanted}, clock.now()
        r = pending
    else:
        r = ProfileRequest(user_id=u.id, status="pending", requested=wanted, previous={k: now[k] for k in wanted})
        db.add(r)
    db.flush()
    audit.record(db, caller.id, "profile.request", "profile_request", r.id, fields=sorted(wanted))
    db.commit()
    return _out(r, db)


def withdraw_request(db: Session, caller: Caller, request_id: int) -> dict:
    r = db.get(ProfileRequest, request_id)
    if not r or r.user_id != caller.id:
        raise HTTPException(404, "Not found")
    if r.status != "pending":
        raise HTTPException(409, "Only a pending request can be withdrawn")
    r.status, r.decided_at = "withdrawn", clock.now()
    audit.record(db, caller.id, "profile.withdraw", "profile_request", r.id)
    db.commit()
    return _out(r, db)


def hr_requests(db: Session, caller: Caller, status: str) -> list[dict]:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    q = select(ProfileRequest).order_by(ProfileRequest.created_at.desc())
    q = q.where(ProfileRequest.status == "pending") if status == "pending" else q.where(ProfileRequest.status != "pending")
    return [_out(r, db, with_person=True) for r in db.scalars(q.limit(100))]


def hr_decide(db: Session, caller: Caller, request_id: int, action: str, note: str | None, values: dict | None) -> dict:
    """approve: apply the request · change: apply HR's edited values · reject: apply nothing (a reason is required)."""
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    r = db.get(ProfileRequest, request_id)
    if not r:
        raise HTTPException(404, "Not found")
    if r.status != "pending":
        raise HTTPException(409, "This request has already been decided")
    u = db.get(User, r.user_id)
    if action == "reject":
        if not (note or "").strip():
            raise HTTPException(422, "Give the employee a reason for the rejection")
        applied = None
    elif action == "approve":
        applied = dict(r.requested)
    elif action == "change":
        applied = _clean(values or {})
        if not applied:
            raise HTTPException(422, "Enter the values to apply")
    else:
        raise HTTPException(422, "action must be approve, change or reject")
    for k, v in (applied or {}).items():
        setattr(u, k, v or None)
    r.status = {"approve": "approved", "change": "changed", "reject": "rejected"}[action]
    r.applied, r.decision_note, r.decided_by, r.decided_at = applied, (note or "").strip() or None, caller.id, clock.now()
    audit.record(db, caller.id, f"profile.{r.status}", "profile_request", r.id, employee=u.name, fields=sorted(applied or r.requested))
    db.commit()
    return _out(r, db, with_person=True)
