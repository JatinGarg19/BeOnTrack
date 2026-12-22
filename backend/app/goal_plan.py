"""The goal sheet: goal types with goals under them, each with a weightage. A new screen's data, separate from the older `goals` table.

- Import: reads only the goal types (the "Variables") and the goals (the "KRA" rows) from an .xlsx scorecard. It deliberately ignores the weightage,
  the goal descriptions, ratings and comments in the file: the AI recommends each goal's description and weightage from the person's role, and
  they can change anything.
- Recommend: the AI proposes goals, types, descriptions and weightages for a role (or only descriptions and weightages for goals that already exist).
- Save: the person's edited sheet. All weightages together add up to at most 80.
"""
import base64
import binascii
import io
import re
import zipfile
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clock
from .ai import goal_plan_ai as ai
from .ai.guards import check_input
from .ai.nudge import NudgeFailed
from .ai.provider import ModelUnavailable
from .goal_types import NOT_AGREED
from .models import AppraisalClaim, Department, Goal, GoalJiraLink, GoalPlan, GoalTemplate, GoalPlanItem, GoalPlanType, User
from .security import Caller

MAX_FILE_BYTES = 2_000_000
MAX_UNZIPPED_BYTES = 30_000_000
MAX_ROWS, MAX_COLS = 600, 12
MAX_TYPES, MAX_GOALS_PER_TYPE = 12, 25
LIMIT = ai.LIMIT

_KNOWN = {"customer success": "Customer Success", "individual goals": "Individual Goals", "future focus": "Future Focus",
          "organisational goals": "Organisational Goals", "organizational goals": "Organisational Goals"}


def _clean(text) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(text or "").replace("\r", ""))).strip()


def _lines(text) -> str:
    """A description with its line breaks kept (one statement per line), blank lines dropped."""
    return "\n".join(x.strip() for x in _clean(text).split("\n") if x.strip())[:2000]


def _type_name(raw: str) -> str:
    name = " ".join(_clean(raw).split())[:80]
    return _KNOWN.get(name.lower(), name[:1].upper() + name[1:])


# ---------------------------------------------------------------- reading a sheet

def parse_sheet(data: bytes) -> dict:
    """{title, designation, department, types:[{name, goals:[{name}]}]} from a scorecard .xlsx. No weightage, description, rating or comment is read."""
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "The file is too big (2 MB at most)")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
                raise HTTPException(422, "The file is not a normal spreadsheet")
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)  # values only: no formulas or macros are run
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Could not read this file. Upload an Excel .xlsx goal sheet.")
    for ws in wb.worksheets:
        rows = []
        for r, row in enumerate(ws.iter_rows(values_only=True)):
            if r >= MAX_ROWS:
                break
            rows.append([_clean(v) if v is not None else "" for v in list(row)[:MAX_COLS]])
        head = next((i for i, r in enumerate(rows) if any(c.lower().startswith("variable") for c in r) and any("kra" in c.lower() for c in r)), None)
        if head is None:
            continue
        cols = rows[head]
        var_c = next(i for i, c in enumerate(cols) if c.lower().startswith("variable"))
        kra_c = next(i for i, c in enumerate(cols) if "kra" in c.lower())
        info = {r[0].lower().rstrip(":"): r[1] for r in rows[:head] if len(r) > 1 and r[0] and r[1]}
        types: list[dict] = []
        cur = None
        for row in rows[head + 1:]:
            cell = lambda c: row[c].strip() if c < len(row) else ""
            var, kra = cell(var_c), cell(kra_c)
            if not (var or kra):
                continue
            if var and not kra and not any(cell(c) for c in range(len(row)) if c not in (var_c, kra_c)):
                continue  # a section heading such as "Performance Focus (Weightage 80%)"
            if var:
                cur = {"name": _type_name(var), "goals": []}
                types.append(cur)
            if cur is not None and kra:
                cur["goals"].append({"name": kra[:160]})
        types = [t for t in types if t["goals"]]
        if types:
            return {"title": f"Goal sheet {info.get('year', '')}".strip(), "designation": info.get("designation", "")[:120],
                    "department": info.get("department", "")[:120], "types": types[:MAX_TYPES]}
    raise HTTPException(422, "No goal sheet found. The file needs a table with the columns Variables, KRA's and Detailed Goal Description.")


# ---------------------------------------------------------------- reading and saving a plan

def _active(db: Session, owner_id: int) -> GoalPlan | None:
    return db.scalar(select(GoalPlan).where(GoalPlan.owner_id == owner_id, GoalPlan.active.is_(True)).order_by(GoalPlan.id.desc()))


def _goal_state(g: Goal | None) -> dict:
    """Where one goal stands with the manager: not_submitted | with_manager | sent_back | rejected | agreed | changed (agreed, then the manager changed its weightage and it is not acknowledged yet)."""
    if g is None or g.status == "closed":
        return {"state": "not_submitted", "manager_reason": None, "recommended_weight": None, "change": None}
    if g.status not in NOT_AGREED:
        state = "changed" if (g.modified_at and not g.modified_ack) else "agreed"  # the manager changed the weightage and the employee has not seen it yet
    elif g.status == "rejected":
        state = "rejected"
    elif (g.awaiting or "manager") == "manager":
        state = "with_manager"
    else:
        state = "sent_back" if (g.recommended_weight is not None or g.manager_reason) else "not_submitted"
    return {"state": state, "manager_reason": g.manager_reason if state in ("sent_back", "rejected") else None,
            "recommended_weight": g.recommended_weight if state == "sent_back" else None,
            "change": {"from": g.modified_from, "to": g.weight, "reason": g.modified_reason} if state == "changed" else None}


def _out(db: Session, plan: GoalPlan, owner: User | None = None) -> dict:
    types = db.scalars(select(GoalPlanType).where(GoalPlanType.plan_id == plan.id).order_by(GoalPlanType.sort_order, GoalPlanType.id)).all()
    items = db.scalars(select(GoalPlanItem).where(GoalPlanItem.plan_id == plan.id).order_by(GoalPlanItem.sort_order, GoalPlanItem.id)).all()
    gids = [i.goal_id for i in items if i.goal_id]
    gmap = {g.id: g for g in db.scalars(select(Goal).where(Goal.id.in_(gids)))} if gids else {}
    shown = {}  # a weightage the manager changed on the goal shows on the sheet (read only: nothing is written here, so no database lock is taken)
    for i in items:
        g = gmap.get(i.goal_id)
        shown[i.id] = float(g.weight) if (g is not None and g.status != "closed" and g.owner_id == plan.owner_id) else i.weightage
    out_types = []
    for t in types:
        goals = [{"id": i.id, "goal_id": i.goal_id, "name": i.name, "description": i.description, "weightage": shown[i.id], **_goal_state(gmap.get(i.goal_id))}
                 for i in items if i.type_id == t.id]
        out_types.append({"id": t.id, "name": t.name, "goals": goals, "weightage": round(sum(g["weightage"] for g in goals), 1)})
    states = [g["state"] for t in out_types for g in t["goals"]]
    owner = owner or db.get(User, plan.owner_id)
    boss = db.get(User, owner.manager_id) if owner.manager_id else None
    pending = states.count("not_submitted") + states.count("sent_back")
    submit = {"pending": pending, "rejected": states.count("rejected"), "with_manager": states.count("with_manager"), "agreed": states.count("agreed"), "changed": states.count("changed"),
              "manager": boss.name if boss else None, "can_submit": bool(boss) and pending > 0}  # a rejected goal does not block sending the others
    return {"id": plan.id, "title": plan.title, "source": plan.source, "role": plan.role, "updated_at": plan.updated_at.isoformat(), "types": out_types, "submit": submit,
            "total": round(sum(t["weightage"] for t in out_types), 1), "limit": LIMIT}


def role_of(db: Session, u: User) -> dict:
    """The role a person's goal sheet is recommended for: the one HR set, else the one the department (then team and title) points to."""
    dept = db.get(Department, u.department_id).name if u.department_id else None
    by_hr = u.goal_role if u.goal_role in ai.ROLES else None
    role = by_hr or ai.guess_role(dept, u.team, u.title)
    return {"role": role, "default": role, "source": "hr" if by_hr else "department", "roles": ai.ROLES, "title": u.title, "department": dept, "team": u.team}


def _role_info(db: Session, caller: Caller, plan: GoalPlan | None = None) -> dict:
    return role_of(db, caller.user)


def person_role(db: Session, caller: Caller, person_id: int) -> dict:
    if not caller.user.is_hr:
        raise HTTPException(403, "Only HR can see or change a goal role")
    u = db.get(User, person_id)
    if u is None or not u.is_active:
        raise HTTPException(404, "Person not found")
    return role_of(db, u)


def set_person_role(db: Session, caller: Caller, person_id: int, role: str | None) -> dict:
    """HR sets the role the person's goals are recommended for (empty = take it from the department again)."""
    if not caller.user.is_hr:
        raise HTTPException(403, "Only HR can change a goal role")
    u = db.get(User, person_id)
    if u is None or not u.is_active:
        raise HTTPException(404, "Person not found")
    role = (role or "").strip() or None
    if role is not None and role not in ai.ROLES:
        raise HTTPException(422, f"Role must be one of: {', '.join(ai.ROLES)}")
    u.goal_role = role
    audit.record(db, caller.id, "plan.set_role", "user", u.id, role=role)
    db.commit()
    return role_of(db, u)


def sheet_types(db: Session, user_id: int) -> list[dict] | None:
    """The goal types on the person's own goal sheet, in sheet order, shaped like the master goal types; None when they have no sheet."""
    plan = _active(db, user_id)
    if plan is None:
        return None
    names = [t.name for t in db.scalars(select(GoalPlanType).where(GoalPlanType.plan_id == plan.id).order_by(GoalPlanType.sort_order, GoalPlanType.id))]
    return [{"key": re.sub(r"[^a-z0-9]+", "_", n.lower()).strip("_"), "label": n, "hint": ""} for n in names] or None


def _locked(db: Session, user_id: int) -> bool:
    """The self-appraisal is submitted: the goal sheet is read-only."""
    from . import cycles
    from .services import appraisal_submitted
    return appraisal_submitted(db, user_id, cycles.active_cycle(db, user_id).id)


def get_plan(db: Session, caller: Caller) -> dict:
    plan = _active(db, caller.id)
    return {"locked": _locked(db, caller.id), "plan": _out(db, plan) if plan else None, "role": _role_info(db, caller, plan), "default_types": ai.DEFAULT_TYPES}


MAX_GOALS = LIMIT // ai.STEP  # at 5 each, 16 goals use the whole 80


def _validate(types_in: list, allow_zero: bool = False) -> list[dict]:
    """Checks what the person (or the AI) wants to save and returns clean types. Everything is bounded; the total is at most 80."""
    if not isinstance(types_in, list) or not types_in:
        raise HTTPException(422, "Add at least one goal type with one goal")
    if len(types_in) > MAX_TYPES:
        raise HTTPException(422, f"At most {MAX_TYPES} goal types")
    out, names, total = [], set(), 0
    for t in types_in:
        name = " ".join(_clean(t.get("name")).split())
        if not 2 <= len(name) <= 80:
            raise HTTPException(422, "Every goal type needs a name of 2 to 80 characters")
        if name.lower() in names:
            raise HTTPException(422, f"The goal type “{name}” appears twice")
        names.add(name.lower())
        goals_in = t.get("goals") or []
        if len(goals_in) > MAX_GOALS_PER_TYPE:
            raise HTTPException(422, f"At most {MAX_GOALS_PER_TYPE} goals under one type")
        goals = []
        for g in goals_in:
            gname = " ".join(_clean(g.get("name")).split())
            if not 2 <= len(gname) <= 160:
                raise HTTPException(422, f"Every goal under “{name}” needs a name of 2 to 160 characters")
            try:
                wf = float(g.get("weightage") or 0)
            except (TypeError, ValueError):
                raise HTTPException(422, f"The weightage of “{gname}” must be a number")
            if wf != int(wf) or int(wf) % ai.STEP:
                raise HTTPException(422, f"The weightage of “{gname}” must be a multiple of {ai.STEP} (0, 5, 10, 15 ...), not {wf:g}")
            w = int(wf)
            if w == 0 and not allow_zero:
                raise HTTPException(422, f"The weightage of “{gname}” must be at least {ai.STEP}")
            if not 0 <= w <= LIMIT:
                raise HTTPException(422, f"The weightage of “{gname}” must be between 0 and {LIMIT}")
            try:
                desc = check_input(_lines(g.get("description"))) if _lines(g.get("description")) else ""
            except ValueError:
                desc = _lines(g.get("description"))[:2000]
            total += w
            goal_id = g.get("goal_id") if isinstance(g.get("goal_id"), int) else None
            goals.append({"name": gname, "description": desc[:2000], "weightage": w, "goal_id": goal_id})
        out.append({"name": name, "goals": goals})
    if not allow_zero and sum(len(t["goals"]) for t in out) > MAX_GOALS:
        raise HTTPException(422, f"At most {MAX_GOALS} goals fit: every goal needs at least {ai.STEP} and all together add up to at most {LIMIT}")
    if round(total, 1) > LIMIT:
        raise HTTPException(422, f"The total weightage across all goal types can be at most {LIMIT}. This sheet adds up to {round(total, 1)}, "
                                 f"so {round(total - LIMIT, 1)} has to come off.")
    return out


def _store(db: Session, plan: GoalPlan, types: list[dict]) -> None:
    db.query(GoalPlanItem).filter(GoalPlanItem.plan_id == plan.id).delete()
    db.query(GoalPlanType).filter(GoalPlanType.plan_id == plan.id).delete()
    db.flush()
    for ti, t in enumerate(types):
        row = GoalPlanType(plan_id=plan.id, name=t["name"], sort_order=ti)
        db.add(row)
        db.flush()
        for gi, g in enumerate(t["goals"]):
            db.add(GoalPlanItem(plan_id=plan.id, type_id=row.id, name=g["name"], description=g["description"], weightage=g["weightage"], sort_order=gi, goal_id=g.get("goal_id")))
    plan.updated_at = clock.now()


def save_plan(db: Session, caller: Caller, types_in: list, title: str | None = None, source: str | None = None) -> dict:
    if _locked(db, caller.id):
        from .services import require_unlocked
        from . import cycles
        require_unlocked(db, caller.id, cycles.active_cycle(db, caller.id).id)
    types = _validate(types_in)
    plan = _active(db, caller.id)
    if plan is None:
        plan = GoalPlan(owner_id=caller.id, title=(title or "Goal sheet")[:120], source=source or "manual", role=_role_info(db, caller)["role"])
        db.add(plan)
        db.flush()
    else:
        if title:
            plan.title = title[:120]
        plan.role = _role_info(db, caller)["role"]
        if source:
            plan.source = source[:200]
    _store(db, plan, types)
    db.flush()
    sync_goals(db, caller.user)
    if plan.proposed_sig:  # the saved sheet is what the AI proposed: it counts as reviewed
        info = _role_info(db, caller)
        if _sig(info["role"], info["department"], _out(db, plan)["types"]) == plan.proposed_sig:
            plan.reviewed_sig = plan.proposed_sig
    audit.record(db, caller.id, "plan.save", "user", caller.id, types=len(types), goals=sum(len(t["goals"]) for t in types), source=plan.source)
    db.commit()
    return get_plan(db, caller)


# ---------------------------------------------------------------- recommendations

def _facts(db: Session, caller: Caller, role: str, plan: GoalPlan | None) -> dict:
    info = _role_info(db, caller, plan)
    return {"role": role, "designation": (plan.designation if plan and plan.designation else None) or info["title"], "department": info["department"] or (plan.department if plan else None)}


def _wanted_role(db: Session, caller: Caller, role: str | None, plan: GoalPlan | None) -> str:
    if role and role not in ai.ROLES:
        raise HTTPException(422, f"Role must be one of: {', '.join(ai.ROLES)}")
    return role or _role_info(db, caller, plan)["default"]


def _sig(role: str, department: str | None, types: list[dict]) -> str:
    """A fingerprint of the sheet as the AI sees it (role, department, goal types, goal names, weightage)."""
    import hashlib, json
    body = [role, department or "", [[t["name"], [[g["name"], int(g["weightage"])] for g in t["goals"]]] for t in types]]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode()).hexdigest()[:32]


def _flat(types: list[dict]) -> list[dict]:
    return [{"id": f"t{ti}g{gi}", "type": t["name"], "name": g["name"], "description": (g.get("description") or "")[:600], "weightage": int(g.get("weightage") or 0)}
            for ti, t in enumerate(types) for gi, g in enumerate(t["goals"])]


def recommend(db: Session, caller: Caller, provider_factory) -> dict:
    """Runs the AI in the backend for this person's role and department and compares its answer with the sheet on file. Returns what would change
    (the proposed sheet and a list of changes), or that no change is required. Nothing is saved. There is no fixed-rule answer here: if the AI
    cannot answer, the person is told so (503) and nothing changes."""
    plan = _active(db, caller.id)
    info = _role_info(db, caller, plan)
    role = info["role"]
    current = _out(db, plan) if plan else None
    types = [t for t in (current["types"] if current else []) if t["goals"]]
    facts = {"role": role, "designation": info["title"], "department": info["department"]}
    try:
        provider = provider_factory()
    except ModelUnavailable as e:
        raise HTTPException(503, f"The AI is not available right now ({e}). Nothing was changed.")
    live = provider.name != "fake"
    changes: list[dict] = []
    cur_sig = _sig(role, info["department"], types) if types else None
    if plan is not None and cur_sig and plan.reviewed_sig == cur_sig:  # this exact sheet was already reviewed (or came from the AI's advice): do not ask again
        where = f"{role}" + (f" in {info['department']}" if info["department"] else "")
        return {"role": role, "department": info["department"], "role_source": info["source"], "provider": provider.name, "live": live, "changed": False,
                "message": f"No change is required. Your goals and weightage already match what the AI recommends for {where}.", "changes": [], "types": current["types"]}
    try:
        if not types:  # no sheet yet: the AI proposes the whole sheet
            tpl = _template(db)
            proposed = ai.recommend_plan(provider, {**facts, "types": [x["name"] for x in tpl.types] if tpl else ai.DEFAULT_TYPES, "limit": LIMIT})
            for t in proposed:
                for g in t["goals"]:
                    g["goal_id"] = None
                    changes.append({"kind": "add", "type": t["name"], "goal": g["name"], "field": "goal", "from": None, "to": g["weightage"]})
        else:
            flat = _flat(types)
            details = ai.recommend_details(provider, {**facts, "goals": flat, "limit": LIMIT})
            proposed = [{**t, "goals": [dict(g) for g in t["goals"]]} for t in types]
            for ti, t in enumerate(proposed):
                for gi, g in enumerate(t["goals"]):
                    d = details[f"t{ti}g{gi}"]
                    if int(g["weightage"]) != int(d["weightage"]):
                        changes.append({"kind": "change", "type": t["name"], "goal": g["name"], "field": "weightage", "from": int(g["weightage"]), "to": int(d["weightage"])})
                        g["weightage"] = int(d["weightage"])
                    if not (g.get("description") or "").strip():
                        changes.append({"kind": "change", "type": t["name"], "goal": g["name"], "field": "description", "from": None, "to": "added"})
                        g["description"] = d["description"]
            for t in proposed:
                t["weightage"] = sum(g["weightage"] for g in t["goals"])
    except (NudgeFailed, ModelUnavailable):
        audit.record(db, caller.id, "plan.recommend", "user", caller.id, role=role, outcome="ai_failed", provider=provider.name)
        db.commit()
        raise HTTPException(503, "The AI could not produce a recommendation right now. Nothing was changed. Try again in a moment.")
    if plan is not None and cur_sig:
        if changes:
            plan.proposed_sig = _sig(role, info["department"], proposed)
        else:
            plan.reviewed_sig = cur_sig
    audit.record(db, caller.id, "plan.recommend", "user", caller.id, role=role, outcome="changes" if changes else "none", provider=provider.name, changes=len(changes))
    db.commit()
    where = f"{role}" + (f" in {info['department']}" if info["department"] else "")
    message = (f"The AI suggests {len(changes)} change{'s' if len(changes) != 1 else ''} for {where}." if changes
               else f"No change is required. Your goals and weightage already match what the AI recommends for {where}.")
    return {"role": role, "department": info["department"], "role_source": info["source"], "provider": provider.name, "live": live, "changed": bool(changes),
            "message": message, "changes": changes, "types": proposed if changes else (current["types"] if current else [])}


def recommend_details(db: Session, caller: Caller, role: str | None, types_in: list, provider_factory) -> dict:
    """Description and weightage for goals that already exist (the sheet on screen). Names and types stay. A description the person already
    wrote is kept; an empty one is filled in. The weightage is always recommended afresh."""
    plan = _active(db, caller.id)
    role = _wanted_role(db, caller, role, plan)
    cleaned = _validate([{**t, "goals": [{**g, "weightage": 0} for g in t.get("goals", [])]} for t in types_in or []], allow_zero=True)
    flat = [{"id": f"t{ti}g{gi}", "type": t["name"], "name": g["name"], "description": g["description"][:300]} for ti, t in enumerate(cleaned) for gi, g in enumerate(t["goals"])]
    if not flat:
        raise HTTPException(422, "Add at least one goal first")
    records = {**_facts(db, caller, role, plan), "goals": flat, "limit": LIMIT}
    provider_name = None
    try:
        provider = provider_factory()
        details, source, provider_name = ai.recommend_details(provider, records), "ai", provider.name
    except (NudgeFailed, ModelUnavailable):
        details, source = ai.rule_based_details(role, flat), "rules"
    for ti, t in enumerate(cleaned):
        for gi, g in enumerate(t["goals"]):
            d = details[f"t{ti}g{gi}"]
            g["weightage"] = d["weightage"]
            g["description"] = g["description"] or d["description"]
    audit.record(db, caller.id, "plan.recommend_details", "user", caller.id, role=role, source=source, provider=provider_name, goals=len(flat))
    db.commit()
    return {"role": role, "source": source, "types": cleaned}


def _parse_upload(content_base64: str) -> dict:
    try:
        data = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "The file could not be read")
    return parse_sheet(data)


def _require_hr(hr: Caller) -> None:
    if not hr.user.is_hr:
        raise HTTPException(403, "Only HR can manage the goals template")


def _template_out(db: Session, t: GoalTemplate | None) -> dict | None:
    if t is None:
        return None
    by = db.get(User, t.uploaded_by)
    return {"id": t.id, "filename": t.filename, "title": t.title, "uploaded_at": t.uploaded_at.isoformat(), "uploaded_by": by.name if by else None,
            "types": t.types, "goals": sum(len(x["goals"]) for x in t.types)}


def _template(db: Session) -> GoalTemplate | None:
    return db.scalar(select(GoalTemplate).where(GoalTemplate.active.is_(True)).order_by(GoalTemplate.id.desc()))


def get_template(db: Session, hr: Caller) -> dict:
    _require_hr(hr)
    return {"template": _template_out(db, _template(db))}


def save_template(db: Session, hr: Caller, filename: str, content_base64: str) -> dict:
    """HR uploads the template for Goals and goal types (an Excel sheet). Only the goal type names and goal names are kept: no weightage,
    description, rating or comment. The older template stays, inactive."""
    _require_hr(hr)
    parsed = _parse_upload(content_base64)
    old = _template(db)
    if old:
        old.active = False
    t = GoalTemplate(filename=_clean(filename)[:160], title=(parsed["title"] or "")[:160], uploaded_by=hr.id, active=True,
                     types=[{"name": x["name"], "goals": [g["name"] for g in x["goals"]]} for x in parsed["types"]])
    db.add(t)
    db.flush()
    audit.record(db, hr.id, "plan.template_upload", "goal_template", t.id, file=t.filename, types=len(t.types), goals=sum(len(x["goals"]) for x in t.types))
    db.commit()
    return get_template(db, hr)


def apply_template(db: Session, hr: Caller, person_id: int, provider_factory) -> dict:
    """HR gives a person the template's goal types and goals as their goal sheet (replacing a sheet they have). The AI then recommends each
    goal's description and weightage for the person's role."""
    from .security import build_caller
    _require_hr(hr)
    tpl = _template(db)
    if tpl is None:
        raise HTTPException(409, "Upload the goals template first")
    u = db.get(User, person_id)
    if u is None or not u.is_active:
        raise HTTPException(404, "Person not found")
    caller = build_caller(db, u)
    if _locked(db, u.id):
        raise HTTPException(409, f"{u.name} has submitted their self-appraisal, so their goals are read-only")
    role = _role_info(db, caller)["role"]
    old = _active(db, caller.id)
    if old:
        old.active = False
    plan = GoalPlan(owner_id=caller.id, title=tpl.title or "Goal sheet", source=f"HR template: {tpl.filename}"[:200], role=role, active=True)
    db.add(plan)
    db.flush()
    _store(db, plan, [{"name": x["name"], "goals": [{"name": g, "description": "", "weightage": 0.0} for g in x["goals"]]} for x in tpl.types])
    db.flush()
    audit.record(db, hr.id, "plan.apply_template", "user", caller.id, template=tpl.id, types=len(tpl.types))
    db.commit()
    rec = recommend_details(db, caller, role, _out(db, plan)["types"], provider_factory)
    _store(db, plan, rec["types"])
    db.flush()
    sync_goals(db, caller.user)
    plan.source = f"{plan.source}; descriptions and weightage recommended by {'AI' if rec['source'] == 'ai' else 'fixed rules'} for {role}"[:200]
    db.commit()
    return get_plan(db, caller)


def apply_template_to_all(db: Session, hr: Caller, replace_existing: bool, provider_factory) -> dict:
    """HR gives everyone the template's goal types and goals as their goal sheet. By default people who already have a sheet keep it; with
    replace_existing their sheet is replaced too (the older one is kept inactive; their goals and Jira evidence move to the new one). Executives
    (whose goals are optional) are left out. The AI is asked once per role, not once per person: people in the same role get the same
    description and weightage recommendations."""
    from .security import build_caller
    _require_hr(hr)
    tpl = _template(db)
    if tpl is None:
        raise HTTPException(409, "Upload the goals template first")
    people = db.scalars(select(User).where(User.is_active.is_(True), User.is_executive.is_(False)).order_by(User.id)).all()
    kept, groups = 0, {}
    for u in people:
        if _locked(db, u.id) or (_active(db, u.id) is not None and not replace_existing):  # a submitted self-appraisal keeps its goals read-only
            kept += 1
            continue
        groups.setdefault(role_of(db, u)["role"], []).append(u)
    base = [{"name": x["name"], "goals": [{"name": g, "description": "", "weightage": 0} for g in x["goals"]]} for x in tpl.types]
    applied, sources = 0, set()
    for role, users in groups.items():
        rec = recommend_details(db, build_caller(db, users[0]), role, base, provider_factory)
        sources.add(rec["source"])
        for u in users:
            old = _active(db, u.id)
            if old:
                old.active = False
            plan = GoalPlan(owner_id=u.id, title=tpl.title or "Goal sheet", role=role, active=True,
                            source=f"HR template: {tpl.filename}; descriptions and weightage recommended by {'AI' if rec['source'] == 'ai' else 'fixed rules'} for {role}"[:200])
            db.add(plan)
            db.flush()
            _store(db, plan, [{"name": t["name"], "goals": [{"name": g["name"], "description": g["description"], "weightage": g["weightage"]} for g in t["goals"]]} for t in rec["types"]])
            db.flush()
            sync_goals(db, u)
            applied += 1
        db.commit()
    audit.record(db, hr.id, "plan.apply_template_all", "goal_template", tpl.id, applied=applied, kept=kept, replace=replace_existing, roles={r: len(v) for r, v in groups.items()})
    db.commit()
    return {"applied": applied, "kept": kept, "roles": {r: len(v) for r, v in groups.items()}, "source": "ai" if "ai" in sources else "rules"}


# ---------------------------------------------------------------- the goals every other screen uses

def _words(text: str) -> set:
    return set(re.findall(r"[a-z]{4,}", (text or "").lower()))


def sync_goals(db: Session, user: User, cycle=None, push: bool = True) -> None:
    """Makes the person's goal sheet the goals that Jira evidence, the self-appraisal, approvals and the home page use. Each sheet goal is one
    goal in the current cycle (created, or updated in place, so its linked Jira issues stay). A goal removed from the sheet, and any goal from
    the older goals screen, is closed; the Jira links and appraisal claims on it move to the closest goal on the sheet so no evidence is lost.
    Does nothing when the person has no sheet, or the cycle is closed. The caller commits."""
    from . import cycles
    plan = _active(db, user.id)
    cycle = cycle or cycles.active_cycle(db, user.id)
    if plan is None or not cycles.is_open(cycle):
        return
    types = {t.id: t for t in db.scalars(select(GoalPlanType).where(GoalPlanType.plan_id == plan.id))}
    items = db.scalars(select(GoalPlanItem).where(GoalPlanItem.plan_id == plan.id).order_by(GoalPlanItem.type_id, GoalPlanItem.sort_order, GoalPlanItem.id)).all()
    existing = list(db.scalars(select(Goal).where(Goal.owner_id == user.id, Goal.cycle_id == cycle.id, Goal.status != "closed")))
    by_id = {g.id: g for g in existing}
    by_key = {(g.category, g.title): g for g in existing}
    taken: set[int] = set()
    mine: list[Goal] = []
    for it in items:
        t = types[it.type_id]
        g = by_id.get(it.goal_id) if it.goal_id else None
        if g is None or g.id in taken:
            g = by_key.get((t.name[:80], it.name[:200]))
            if g is not None and g.id in taken:
                g = None
        if g is None:
            g = Goal(cycle_id=cycle.id, owner_id=user.id, manager_id=user.manager_id, title=it.name[:200], category=t.name[:80], success_criteria=it.name[:500],
                     weight=int(it.weightage), status="draft" if user.manager_id else "active", awaiting="employee")
            db.add(g)
            db.flush()
        elif push:
            changed = (g.title, g.category, g.weight) != (it.name[:200], t.name[:80], int(it.weightage))
            g.title, g.category, g.success_criteria, g.weight = it.name[:200], t.name[:80], it.name[:500], int(it.weightage)
            if not user.manager_id:
                g.status = "active"
            elif changed:  # a change to an agreed or submitted goal goes back to the manager only when the person submits again
                g.status, g.awaiting, g.recommended_weight = "draft", "employee", None
        it.goal_id = g.id
        taken.add(g.id)
        mine.append(g)
    for old in existing:
        if old.id in taken:
            continue
        if mine:
            mw = _words(old.title + " " + (old.success_criteria or ""))
            target = max(mine, key=lambda x: (len(mw & _words(x.title)) + (3 if x.category == old.category else 0)))
            have = {l.snapshot_id for l in db.scalars(select(GoalJiraLink).where(GoalJiraLink.goal_id == target.id))}
            for l in db.scalars(select(GoalJiraLink).where(GoalJiraLink.goal_id == old.id)).all():
                if l.snapshot_id in have:
                    db.delete(l)
                else:
                    l.goal_id = target.id
                    have.add(l.snapshot_id)
            db.query(AppraisalClaim).filter(AppraisalClaim.goal_id == old.id).update({"goal_id": target.id})
        old.status = "closed"
    db.flush()


def ensure_goals(db: Session, caller: Caller) -> None:
    """Screens call this before reading goals: if the sheet and the goals of the current cycle differ (another cycle, an older sheet), they are brought in line."""
    from . import cycles
    plan = _active(db, caller.id)
    if plan is None:
        return
    cycle = cycles.active_cycle(db, caller.id)
    want = {i.goal_id for i in db.scalars(select(GoalPlanItem).where(GoalPlanItem.plan_id == plan.id))}
    have = set(db.scalars(select(Goal.id).where(Goal.owner_id == caller.id, Goal.cycle_id == cycle.id, Goal.status != "closed")))
    if want != have:
        sync_goals(db, caller.user, cycle, push=False)
        db.commit()


def submit_plan(db: Session, caller: Caller) -> dict:
    """The person sends the saved sheet to their manager. Only goals that are not with the manager yet are sent; the manager then sees them
    under Team reviews to agree, change the weightage of, or reject."""
    from . import cycles
    if _active(db, caller.id) is None:
        raise HTTPException(409, "There is no goal sheet to submit yet")
    if _locked(db, caller.id):
        from .services import require_unlocked
        require_unlocked(db, caller.id, cycles.active_cycle(db, caller.id).id)
    ensure_goals(db, caller)
    cycle = cycles.active_cycle(db, caller.id)
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id, Goal.cycle_id == cycle.id, Goal.status != "closed").order_by(Goal.id)).all()
    if not goals:
        raise HTTPException(409, "There is no goal sheet to submit yet")
    cycles.require_open(cycle)
    if not caller.user.manager_id:
        raise HTTPException(409, "You have no manager, so your goals are agreed automatically")
    goals = [g for g in goals if g.status != "rejected"]  # a rejected goal is decided: it stays as it is until the employee changes or removes it
    if sum(g.weight for g in goals) > LIMIT:
        raise HTTPException(422, f"The total weightage can be at most {LIMIT}")
    if any(g.weight < ai.STEP for g in goals):
        raise HTTPException(422, f"Every goal needs a weightage of at least {ai.STEP}")
    pend = [g for g in goals if g.status in NOT_AGREED and (g.awaiting or "manager") == "employee"]
    if not pend:
        raise HTTPException(409, "Nothing to submit: every goal is already with your manager or agreed")
    for g in pend:
        g.awaiting, g.recommended_weight = "manager", None
    audit.record(db, caller.id, "plan.submit", "user", caller.id, goals=len(pend))
    db.commit()
    return get_plan(db, caller)
