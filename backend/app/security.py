"""Sessions, CSRF and role scope. Identity always comes from the signed session, never from request bodies."""
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Department, Goal, SelfAppraisal, User

SESSION_COOKIE = "bot_session"
CSRF_COOKIE = "bot_csrf"
CSRF_HEADER = "x-csrf-token"
SESSION_MAX_AGE = 8 * 3600


def _serializer(salt: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings().session_secret, salt=salt)


def issue_session(user_id: int) -> tuple[str, str]:
    csrf = secrets.token_urlsafe(24)
    return _serializer("session").dumps({"uid": user_id, "csrf": csrf}), csrf


def read_session(token: str | None) -> dict | None:
    if not token:
        return None
    try:
        return _serializer("session").loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None


def issue_context(user_id: int, max_age_note: str = "mcp") -> str:
    """Signed per-request caller context for the MCP server (no tool takes a user ID argument)."""
    return _serializer("mcp-context").dumps({"uid": user_id, "use": max_age_note})


def read_context(token: str, max_age: int = 3600) -> int:
    try:
        return int(_serializer("mcp-context").loads(token, max_age=max_age)["uid"])
    except (BadSignature, SignatureExpired, KeyError, ValueError) as e:
        raise PermissionError("invalid or expired caller context") from e


@dataclass
class Caller:
    user: User
    is_manager: bool
    report_ids: set[int]

    @property
    def id(self) -> int:
        return self.user.id


def build_caller(db: Session, user: User) -> Caller:
    reports = set(db.scalars(select(User.id).where(User.manager_id == user.id, User.is_active.is_(True))))
    return Caller(user=user, is_manager=bool(reports), report_ids=reports)


def current_caller(request: Request, db: Session = Depends(get_db)) -> Caller:
    data = read_session(request.cookies.get(SESSION_COOKIE))
    if not data:
        raise HTTPException(401, "Sign in required")
    user = db.get(User, data["uid"])
    if not user or not user.is_active:
        raise HTTPException(401, "Sign in required")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        sent = request.headers.get(CSRF_HEADER)
        if not sent or not secrets.compare_digest(sent, data.get("csrf", "")):
            raise HTTPException(403, "CSRF check failed")
    return build_caller(db, user)


# ---- scope checks: 404 for records the caller may not see, 403 for actions they may not take ----

LEADERSHIP = "Leadership"


def is_leadership(db: Session, user_id: int) -> bool:
    """Members of the Leadership team. HR sees only their profile: never their goals, evidence or appraisals."""
    u = db.get(User, user_id)
    dept = db.get(Department, u.department_id) if u and u.department_id else None
    return bool(dept and dept.name == LEADERSHIP)


def can_view_goal(caller: Caller, goal: Goal, db: Session | None = None) -> bool:
    if goal.owner_id == caller.id or goal.owner_id in caller.report_ids:
        return True
    return caller.user.is_hr and db is not None and not is_leadership(db, goal.owner_id)


def visible_goal(db: Session, caller: Caller, goal_id: int) -> Goal:
    goal = db.get(Goal, goal_id)
    if not goal or not can_view_goal(caller, goal, db):
        raise HTTPException(404, "Not found")
    return goal


def own_goal(db: Session, caller: Caller, goal_id: int) -> Goal:
    goal = visible_goal(db, caller, goal_id)
    if goal.owner_id != caller.id:
        raise HTTPException(403, "Only the goal owner can do this")
    return goal


def visible_appraisal(db: Session, caller: Caller, appraisal_id: int) -> SelfAppraisal:
    ap = db.get(SelfAppraisal, appraisal_id)
    if not ap:
        raise HTTPException(404, "Not found")
    if ap.employee_id == caller.id or (caller.user.is_hr and not is_leadership(db, ap.employee_id)):
        return ap
    if ap.employee_id in caller.report_ids and ap.status == "submitted":
        return ap
    raise HTTPException(404, "Not found")
