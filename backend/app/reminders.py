"""Reminders between people: HR to managers and employees, a manager to their reports, an employee to their own manager.

- Who may remind whom, and about what, is checked in code (403 otherwise). Only the recipient can read or close a reminder.
- One reminder per sender, recipient and topic every 24 hours, and at most 30 a day per sender.
- Delivery is in-app. Email is designed in (email_status) but off until a mail service and approval exist.
- AI help (app.ai.nudge) drafts the text, ranks whom to remind and summarises an inbox. The facts it works from are computed
  here from records the sender may already see; for Leadership recipients HR gets the deadline only (HR sees their profile only).
  Each AI step has a fixed-rule fallback, labelled as such.
"""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit, clock, cycles, services
from .ai import nudge
from .ai.guards import check_input
from .ai.provider import ModelUnavailable
from .config import settings
from .goal_types import NOT_AGREED
from .models import Goal, GoalJiraLink, ManagerReview, Reminder, SelfAppraisal, User
from .security import Caller, is_leadership

TOPICS = {
    "review_goals": "Review and update your goals",
    "update_progress": "Update goal progress",
    "link_jira": "Link this week's Jira work",
    "start_appraisal": "Start your self-appraisal",
    "submit_appraisal": "Submit your self-appraisal",
    "agree_goals": "Agree draft goals",
    "review_appraisal": "Review a submitted self-appraisal",
    "other": "Other",
}
TO_REPORT = ["review_goals", "update_progress", "link_jira", "start_appraisal", "submit_appraisal", "other"]
TO_MANAGER = ["agree_goals", "review_appraisal", "other"]
MAX_MESSAGE = 600
DAILY_CAP = 30


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _first(name: str) -> str:
    return (name or "").split(" ")[0]


def _relations(db: Session, caller: Caller, recipient: User) -> list[str]:
    rel = []
    if recipient.id == caller.id or not recipient.is_active:
        return rel
    if recipient.id in caller.report_ids:
        rel.append("report")
    if caller.user.manager_id == recipient.id:
        rel.append("manager")
    if caller.user.is_hr:
        rel.append("hr")
    return rel


def _topics_for(db: Session, rel: list[str], recipient: User) -> list[str]:
    if "hr" in rel:
        return list(TOPICS)
    out = []
    if "report" in rel:
        out += TO_REPORT
    if "manager" in rel:
        out += [t for t in TO_MANAGER if t not in out]
    return out


def recipients(db: Session, caller: Caller) -> list[dict]:
    users = db.scalars(select(User).where(User.is_active.is_(True), User.id != caller.id).order_by(User.name)).all()
    out = []
    for u in users:
        rel = _relations(db, caller, u)
        if not rel:
            continue
        label = "Your manager" if "manager" in rel else "Your reportee" if "report" in rel else "Via HR"
        out.append({"id": u.id, "name": u.name, "title": u.title, "relation": label, "topics": _topics_for(db, rel, u),
                    "is_manager": db.scalar(select(func.count()).select_from(User).where(User.manager_id == u.id, User.is_active.is_(True))) > 0})
    order = {"Your manager": 0, "Your reportee": 1, "Via HR": 2}
    return sorted(out, key=lambda r: (order[r["relation"]], r["name"]))


def _check(db: Session, caller: Caller, recipient_id: int, topic: str) -> User:
    r = db.get(User, recipient_id)
    if not r or not r.is_active:
        raise HTTPException(404, "Not found")
    rel = _relations(db, caller, r)
    if not rel:
        raise HTTPException(403, "You can remind your own manager, your reports, or (HR) anyone in the organisation")
    if topic not in _topics_for(db, rel, r):
        raise HTTPException(403, f"'{TOPICS.get(topic, topic)}' is not a reminder you can send to {r.name}")
    return r


# ---------------- facts, from records the sender may see ----------------

def facts(db: Session, caller: Caller, recipient: User, topic: str) -> list[str]:
    cycle = services.current_cycle(db, caller)
    today = settings().today
    days_left = (cycle.window_close - today).days
    deadline = (f"the appraisal window closes on {cycle.window_close.isoformat()} ({days_left} days left)" if days_left >= 0
                else f"the {cycle.code.replace('-', ' ')} appraisal window closed on {cycle.window_close.isoformat()}")
    if caller.user.is_hr and recipient.id not in caller.report_ids and is_leadership(db, recipient.id):
        return [deadline]  # HR sees only the profile of the Leadership team
    out = []
    if topic in ("review_goals", "update_progress", "link_jira"):
        goals = db.scalars(select(Goal).where(Goal.owner_id == recipient.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed", Goal.status.not_in(tuple(NOT_AGREED)))).all()
        if topic == "review_goals":
            risk = sum(g.status == "at_risk" for g in goals)
            out.append(_n(len(goals), "agreed goal", "agreed goals") + (f", {risk} at risk" if risk else ""))
        if topic == "update_progress":
            stale = [g for g in goals if g.metric_target is not None and g.status in ("active", "at_risk")
                     and (g.metric_updated_at is None or (today - g.metric_updated_at.date()).days >= 14)]
            out.append(_n(len(stale), "measured goal", "measured goals") + " without an update in the last 14 days" if stale else "measured goals are up to date")
        if topic == "link_jira":
            last = db.scalar(select(func.max(GoalJiraLink.created_at)).join(Goal, GoalJiraLink.goal_id == Goal.id)
                             .where(Goal.owner_id == recipient.id, Goal.cycle_id.in_(cycles.goal_cycle_ids(db, cycle)), Goal.status != "closed"))
            out.append("last Jira issue linked " + _n((today - last.date()).days, "day ago", "days ago") if last else "no Jira issues linked yet")
    if topic in ("start_appraisal", "submit_appraisal"):
        ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == recipient.id))
        out.append("self-appraisal not started" if not ap else f"self-appraisal status: {ap.status}")
    if topic == "agree_goals":
        if "manager" in _relations(db, caller, recipient) and not caller.user.is_hr:
            n = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == caller.id, Goal.status.in_(tuple(NOT_AGREED))))
            out.append(_n(n, "of my draft goals is", "of my draft goals are") + " waiting for your agreement")
        else:
            reports = select(User.id).where(User.manager_id == recipient.id)
            n = db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id.in_(reports), Goal.status.in_(tuple(NOT_AGREED))))
            out.append(_n(n, "draft goal from your team is", "draft goals from your team are") + " waiting for agreement")
    if topic == "review_appraisal":
        if "manager" in _relations(db, caller, recipient) and not caller.user.is_hr:
            ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
            if ap and ap.status == "submitted" and ap.submitted_at:
                out.append(f"my self-appraisal was submitted on {ap.submitted_at.date().isoformat()} and is waiting for your review")
            else:
                out.append("my self-appraisal is not submitted yet")
        else:
            waiting = db.scalar(select(func.count()).select_from(SelfAppraisal).join(User, SelfAppraisal.employee_id == User.id)
                                .outerjoin(ManagerReview, ManagerReview.appraisal_id == SelfAppraisal.id)
                                .where(User.manager_id == recipient.id, SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.status == "submitted",
                                       (ManagerReview.id.is_(None)) | (ManagerReview.status != "submitted")))
            out.append(_n(waiting, "submitted self-appraisal from your team is", "submitted self-appraisals from your team are") + " waiting for review")
    out.append(deadline)
    return out


def _template(sender: User, recipient: User, topic: str, fs: list[str]) -> str:
    return f"Hi {_first(recipient.name)}, a quick reminder: {TOPICS[topic].lower()}. " + "; ".join(fs).capitalize() + f". Thanks, {_first(sender.name)}"


def draft(db: Session, caller: Caller, recipient_id: int, topic: str, provider_factory) -> dict:
    r = _check(db, caller, recipient_id, topic)
    fs = facts(db, caller, r, topic)
    records = {"sender_role": "HR" if caller.user.is_hr else "manager" if recipient_id in caller.report_ids else "employee",
               "sender_first_name": _first(caller.user.name), "recipient_first_name": _first(r.name), "topic_label": TOPICS[topic], "facts": fs}
    try:
        provider = provider_factory()
        msg, source, name = nudge.draft(provider, records), "ai", provider.name
    except (nudge.NudgeFailed, ModelUnavailable):  # model down or output unusable: fixed template
        msg, source, name = _template(caller.user, r, topic, fs), "template", None
    audit.record(db, caller.id, "reminder.draft", "user", r.id, topic=topic, source=source, provider=name)
    db.commit()
    return {"message": msg, "source": source, "facts": fs}


def send(db: Session, caller: Caller, recipient_id: int, topic: str, message: str, drafted_by_ai: bool) -> dict:
    r = _check(db, caller, recipient_id, topic)
    message = check_input(message)
    if len(message) > MAX_MESSAGE:
        raise HTTPException(422, f"Keep reminders under {MAX_MESSAGE} characters")
    now = clock.now()
    recent = db.scalar(select(Reminder).where(Reminder.sender_id == caller.id, Reminder.recipient_id == r.id, Reminder.topic == topic,
                                              Reminder.created_at >= now - timedelta(hours=24)))
    if recent:
        raise HTTPException(429, f"You already reminded {r.name} about this in the last 24 hours")
    today_count = db.scalar(select(func.count()).select_from(Reminder).where(Reminder.sender_id == caller.id,
                                                                             Reminder.created_at >= now - timedelta(hours=24)))
    if today_count >= DAILY_CAP:
        raise HTTPException(429, f"Daily limit of {DAILY_CAP} reminders reached")
    rem = Reminder(sender_id=caller.id, recipient_id=r.id, topic=topic, message=message, drafted_by_ai=drafted_by_ai,
                   email_status="off" if not settings_email_enabled() else "queued")
    db.add(rem)
    db.flush()
    audit.record(db, caller.id, "reminder.send", "reminder", rem.id, recipient_id=r.id, topic=topic, drafted_by_ai=drafted_by_ai)
    db.commit()
    return _out(db, rem, caller)


def settings_email_enabled() -> bool:
    return False  # email delivery is not built yet; see the module docstring


def _out(db: Session, r: Reminder, caller: Caller) -> dict:
    sender, recipient = db.get(User, r.sender_id), db.get(User, r.recipient_id)
    status = "dismissed" if r.dismissed_at else "done" if r.done_at else "read" if r.read_at else "unread"
    return {"id": r.id, "topic": r.topic, "topic_label": TOPICS.get(r.topic, r.topic), "message": r.message, "drafted_by_ai": r.drafted_by_ai,
            "email_status": r.email_status, "created_at": r.created_at.isoformat(), "status": status,
            "from": {"id": sender.id, "name": sender.name, "title": sender.title, "photo": sender.photo},
            "to": {"id": recipient.id, "name": recipient.name, "title": recipient.title, "photo": recipient.photo},
            "direction": "received" if r.recipient_id == caller.id else "sent",
            "appraisals": _appraisals_to_review(db, r) if r.recipient_id == caller.id else []}


def _appraisals_to_review(db: Session, r: Reminder) -> list[dict]:
    """For a "review a submitted self-appraisal" reminder: the recipient's reports whose appraisal is waiting, so the screen can open it."""
    if r.topic != "review_appraisal":
        return []
    from .cycles import active_cycle
    cycle = active_cycle(db, r.recipient_id)  # the cycle the recipient is viewing
    rows = db.execute(select(User.id, User.name, SelfAppraisal.id).join(SelfAppraisal, SelfAppraisal.employee_id == User.id)
                      .where(User.manager_id == r.recipient_id, SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.status == "submitted")
                      .order_by(User.name)).all()
    return [{"user_id": uid, "name": name, "appraisal_id": aid} for uid, name, aid in rows]


def inbox(db: Session, caller: Caller) -> dict:
    got = db.scalars(select(Reminder).where(Reminder.recipient_id == caller.id).order_by(Reminder.created_at.desc())).all()
    sent = db.scalars(select(Reminder).where(Reminder.sender_id == caller.id).order_by(Reminder.created_at.desc()).limit(50)).all()
    return {"received": [_out(db, r, caller) for r in got if not r.dismissed_at],
            "sent": [_out(db, r, caller) for r in sent],
            "unread": sum(1 for r in got if not r.read_at and not r.dismissed_at),
            "email": "off: reminders are shown in BeOnTrack only"}


def unread_count(db: Session, caller: Caller) -> int:
    return db.scalar(select(func.count()).select_from(Reminder).where(Reminder.recipient_id == caller.id, Reminder.read_at.is_(None),
                                                                      Reminder.dismissed_at.is_(None)))


def mark(db: Session, caller: Caller, reminder_id: int, action: str) -> dict:
    r = db.get(Reminder, reminder_id)
    if not r or r.recipient_id != caller.id:
        raise HTTPException(404, "Not found")
    now = clock.now()
    if action == "read":
        r.read_at = r.read_at or now
    elif action == "done":
        r.read_at, r.done_at = r.read_at or now, now
    elif action == "reopen":
        r.done_at = None
    elif action == "dismiss":
        r.read_at, r.dismissed_at = r.read_at or now, now
    else:
        raise HTTPException(422, "action must be read, done, reopen or dismiss")
    audit.record(db, caller.id, f"reminder.{action}", "reminder", r.id)
    db.commit()
    return _out(db, r, caller)


# ---------------- AI: whom to remind, and what to do first ----------------

def _candidates(db: Session, caller: Caller) -> list[dict]:
    """Rule-based candidates within the caller's scope, most pressing first. The AI only orders and explains these."""
    cycle = services.current_cycle(db, caller)
    today = settings().today
    days_left = (cycle.window_close - today).days
    if days_left < 0:
        return []  # a closed cycle: nothing left to remind anyone about
    now = clock.now()
    cands = []

    def add(u: User, topic: str, priority: int):
        if any(c["recipient_id"] == u.id and c["topic"] == topic for c in cands):
            return
        recent = db.scalar(select(Reminder.id).where(Reminder.sender_id == caller.id, Reminder.recipient_id == u.id, Reminder.topic == topic,
                                                     Reminder.created_at >= now - timedelta(hours=24)))
        if recent:
            return
        cands.append({"recipient_id": u.id, "name": u.name, "topic": topic, "topic_label": TOPICS[topic], "priority": priority,
                      "facts": facts(db, caller, u, topic)})

    people = {u.id: u for u in recipients_users(db, caller)}
    for u in people.values():
        rel = _relations(db, caller, u)
        topics = _topics_for(db, rel, u)
        leadership_hidden = caller.user.is_hr and u.id not in caller.report_ids and is_leadership(db, u.id)
        if leadership_hidden:
            continue  # nothing HR can see to base a suggestion on
        ap = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == u.id))
        if "manager" in rel and not caller.user.is_hr:
            mine = db.scalar(select(SelfAppraisal).where(SelfAppraisal.cycle_id == cycle.id, SelfAppraisal.employee_id == caller.id))
            if mine and mine.status == "submitted":
                rev = db.scalar(select(ManagerReview).where(ManagerReview.appraisal_id == mine.id))
                if not rev or rev.status != "submitted":
                    add(u, "review_appraisal", 1)
            if db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == caller.id, Goal.status.in_(tuple(NOT_AGREED)))):
                add(u, "agree_goals", 2)
            continue
        if "start_appraisal" in topics and not ap and days_left <= 21:
            add(u, "start_appraisal", 1 if days_left <= 7 else 3)
        if "review_goals" in topics and db.scalar(select(func.count()).select_from(Goal).where(Goal.owner_id == u.id, Goal.status == "at_risk")):
            add(u, "review_goals", 4 if caller.user.is_hr and u.id not in caller.report_ids else 2)  # for HR, reviews and deadlines come first
        if caller.user.is_hr and "review_appraisal" in topics and people_reports(db, u.id):
            f = facts(db, caller, u, "review_appraisal")
            if not f[0].startswith("0 "):
                add(u, "review_appraisal", 2)
        if caller.user.is_hr and "agree_goals" in topics and people_reports(db, u.id):
            f = facts(db, caller, u, "agree_goals")
            if not f[0].startswith("0 "):
                add(u, "agree_goals", 3)
    cands.sort(key=lambda c: (c["priority"], c["name"]))
    for i, c in enumerate(cands[:15], 1):
        c["candidate_id"] = i
    return cands[:15]


def recipients_users(db: Session, caller: Caller) -> list[User]:
    users = db.scalars(select(User).where(User.is_active.is_(True), User.id != caller.id).order_by(User.name)).all()
    return [u for u in users if _relations(db, caller, u)]


def people_reports(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.manager_id == user_id, User.is_active.is_(True)))


def suggestions(db: Session, caller: Caller, provider_factory) -> dict:
    cands = _candidates(db, caller)
    if not cands:
        return {"suggestions": [], "source": "rules", "note": "Nobody in your scope has anything pending right now."}
    view = [{"candidate_id": c["candidate_id"], "name": c["name"], "topic_label": c["topic_label"], "facts": c["facts"]} for c in cands]
    by_id = {c["candidate_id"]: c for c in cands}
    try:
        provider = provider_factory()
        picks, source = nudge.rank(provider, view), "ai"
    except (nudge.NudgeFailed, ModelUnavailable):  # fall back to the rule order
        picks, source = [{"candidate_id": c["candidate_id"], "reason": c["facts"][0]} for c in cands[:5]], "rules"
    out = [{"recipient_id": by_id[p["candidate_id"]]["recipient_id"], "name": by_id[p["candidate_id"]]["name"],
            "topic": by_id[p["candidate_id"]]["topic"], "topic_label": by_id[p["candidate_id"]]["topic_label"],
            "reason": p["reason"], "facts": by_id[p["candidate_id"]]["facts"]} for p in picks]
    return {"suggestions": out, "source": source, "considered": len(cands), "note": None}


def summary(db: Session, caller: Caller, provider_factory) -> dict:
    today = clock.now()
    open_ = db.scalars(select(Reminder).where(Reminder.recipient_id == caller.id, Reminder.done_at.is_(None), Reminder.dismissed_at.is_(None))
                       .order_by(Reminder.created_at)).all()
    if not open_:
        return {"items": [], "source": "rules", "note": "No open reminders."}
    view = [{"reminder_id": r.id, "from": db.get(User, r.sender_id).name, "topic_label": TOPICS.get(r.topic, r.topic), "message": r.message,
             "days_old": (today - r.created_at).days} for r in open_]
    try:
        provider = provider_factory()
        items, source = nudge.summarise(provider, view), "ai"
    except (nudge.NudgeFailed, ModelUnavailable):  # fall back to grouping by topic
        groups: dict = {}
        for v in view:
            groups.setdefault(v["topic_label"], []).append(v["reminder_id"])
        items, source = [{"reminder_ids": ids, "action": label} for label, ids in list(groups.items())[:3]], "rules"
    return {"items": items, "source": source, "open": len(open_), "note": None}
