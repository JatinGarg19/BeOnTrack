"""HR-only export and import of the organisation structure, to keep managers in sync with the HR system.

Export: one CSV row per active person (employee_id, name, title, department, team, location, manager_id, start_date, status).
`employee_id` is the BeOnTrack user name, the key that matches people between the two systems. Cells that a spreadsheet
could run as a formula (starting with = + - @) are prefixed with an apostrophe.

Import is two steps:
1. preview: parse and validate the whole file against the final structure it would produce, and list every change.
   Nothing is written. Any error blocks the import.
2. apply: HR confirms; the server re-reads the same file (checked by its SHA-256), validates again and applies every change
   in one transaction, audit-logging each one. Either everything is applied or nothing is.

Rules: required columns employee_id, name and manager_id; blank cells in optional columns leave values unchanged; exactly one
person at the top (blank manager_id), and it must stay the current top; no reporting loops; managers must exist in the final
structure; departments must already exist (an import never creates departments); someone removed in BeOnTrack but active in
the file comes back ("rejoin", shown in the preview for HR to confirm); status "inactive" removes a person only when
nobody active reports to them in the file and they are not protected (the demo sign-in accounts and the importing HR user).
People who are not in the file are listed as a warning and left unchanged: an import never removes anyone silently.
"""
import csv
import hashlib
import io
import re
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .models import Department, User
from .security import Caller

COLUMNS = ["employee_id", "name", "title", "department", "team", "location", "manager_id", "start_date", "status"]
REQUIRED = {"employee_id", "name", "manager_id"}
FIELDS = ("name", "title", "department", "team", "location", "start_date")
MAX_BYTES, MAX_ROWS = 1_000_000, 5000
KINDS = ("manager", "update", "new", "rejoin", "remove")
LIMITS = {"name": 120, "title": 120, "team": 80, "location": 80}
_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{1,79}$")
PROTECTED = {"employee.demo", "manager.demo", "hr.demo", "executive.demo"}  # the demo sign-in accounts


def _require_hr(caller: Caller) -> None:
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")


def _safe_cell(v) -> str:
    """Stops a spreadsheet from running a cell as a formula (CSV injection)."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def _unsafe_cell(s: str) -> str:
    """Undoes _safe_cell when a file exported here comes back."""
    return s[1:] if s[:2] in ("'=", "'+", "'-", "'@") else s


def export_csv(db: Session, caller: Caller) -> str:
    _require_hr(caller)
    users = db.scalars(select(User).where(User.is_active.is_(True))).all()
    by_id = {u.id: u for u in users}
    depts = {d.id: d.name for d in db.scalars(select(Department))}
    # Managers before their reports (top of the organisation first), so the file reads top-down.
    depth = {}

    def level(u):
        if u.id not in depth:
            depth[u.id] = 0 if not u.manager_id or u.manager_id not in by_id else level(by_id[u.manager_id]) + 1
        return depth[u.id]

    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(COLUMNS)
    for u in sorted(users, key=lambda u: (level(u), depts.get(u.department_id, ""), u.name)):
        mgr = by_id.get(u.manager_id)
        w.writerow([_safe_cell(x) for x in (u.username, u.name, u.title, depts.get(u.department_id, ""), u.team, u.location,
                                            mgr.username if mgr else "", u.start_date.isoformat() if u.start_date else "", "active")])
    audit.record(db, caller.id, "hr.org_export", "user", caller.id, people=len(users))
    db.commit()
    return "\ufeff" + out.getvalue()  # byte-order mark so Excel opens it as UTF-8


def _decode(text: str) -> str:
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 1 MB")
    return text.lstrip("\ufeff")


def _plan(db: Session, caller: Caller, text: str) -> dict:
    text = _decode(text)
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    errors, warnings, changes = [], [], []
    missing = REQUIRED - set(headers)
    if missing:
        return {"errors": [{"row": 1, "employee_id": None, "message": f"Missing required column(s): {', '.join(sorted(missing))}"}],
                "warnings": [], "changes": [], "rows": 0}
    unknown = [h for h in headers if h not in COLUMNS]
    if unknown:
        warnings.append(f"Ignored unknown column(s): {', '.join(unknown)}")
    reader.fieldnames = headers

    users = db.scalars(select(User)).all()
    by_name = {u.username: u for u in users}
    depts = {d.name: d.id for d in db.scalars(select(Department))}
    dept_name = {v: k for k, v in depts.items()}
    current_root = next((u for u in users if u.is_active and u.manager_id is None), None)
    root_names = {u.username for u in users if u.is_active and u.manager_id is None}  # a separate line of the organisation (for example HR) can also have a blank manager_id

    rows, seen = [], {}
    for i, raw in enumerate(reader, start=2):  # row 1 is the header
        if i - 1 > MAX_ROWS:
            errors.append({"row": i, "employee_id": None, "message": f"More than {MAX_ROWS} rows"})
            break
        r = {k: _unsafe_cell((v or "").strip()) for k, v in raw.items() if k in COLUMNS}
        if not any(r.values()):
            continue  # blank line
        eid = r.get("employee_id", "").lower()
        r["employee_id"], r["manager_id"] = eid, r.get("manager_id", "").lower()

        def err(msg, eid=eid, i=i):
            errors.append({"row": i, "employee_id": eid or None, "message": msg})

        if not _ID.match(eid):
            err("employee_id must be 2-80 characters: lower-case letters, digits, dot, dash or underscore")
            continue
        if eid in seen:
            err(f"Duplicate employee_id (also on row {seen[eid]})")
            continue
        seen[eid] = i
        if not r.get("name"):
            err("name is required")
        for f, n in LIMITS.items():
            if len(r.get(f, "")) > n:
                err(f"{f} is longer than {n} characters")
        if r.get("department") and r["department"] not in depts:
            err(f"Unknown department '{r['department']}' (an import never creates departments)")
        if r.get("start_date"):
            try:
                date.fromisoformat(r["start_date"])
            except ValueError:
                err("start_date must be YYYY-MM-DD")
        status = (r.get("status") or "active").lower()
        if status not in ("active", "inactive"):
            err("status must be active or inactive")
        r["status"], r["_row"] = status, i
        rows.append(r)

    # The final structure: everyone active today, updated by the file.
    uname = {u.id: u.username for u in users}
    final = {u.username: {"manager": uname.get(u.manager_id, ""), "active": True} for u in users if u.is_active}
    for r in rows:
        final[r["employee_id"]] = {"manager": r["manager_id"], "active": r["status"] == "active"}
    active = {k for k, v in final.items() if v["active"]}

    for r in rows:
        eid, i = r["employee_id"], r["_row"]
        u = by_name.get(eid)

        def err(msg, eid=eid, i=i):
            errors.append({"row": i, "employee_id": eid, "message": msg})

        if r["status"] == "inactive":
            if not u:
                err("status inactive for someone who is not in BeOnTrack")
            elif not u.is_active:
                pass  # already removed: nothing to do, so re-sending the same file is harmless
            elif eid in PROTECTED or u.id == caller.id:
                err("This account cannot be removed by an import (demo sign-in or your own account)")
            elif current_root and u.id == current_root.id:
                err("The top of the organisation cannot be removed")
            else:
                still = sorted(k for k in active if final[k]["manager"] == eid)
                if still:
                    err(f"Cannot remove: {len(still)} active people still report to them in the file ({', '.join(still[:3])})")
            continue
        m = r["manager_id"]
        if not m:
            if eid not in root_names:
                err("Only a current top of the organisation can have a blank manager_id")
        elif m == eid:
            err("A person cannot be their own manager")
        elif m in final and not final[m]["active"]:
            err(f"Manager '{m}' is marked inactive in this file; move their reports first")
        elif m not in active:
            err(f"Manager '{m}' is not an active person in BeOnTrack or in the file")
        if u and current_root and u.id == current_root.id and m:
            err("The top of the organisation cannot report to anyone")

    # Reporting loops in the final structure.
    looped = set()
    for start in active:
        path, x = [], start
        while x and x in active and x not in path:
            path.append(x)
            x = final[x]["manager"]
        if x and x in path and start not in looped:
            loop = path[path.index(x):]
            looped |= set(loop)
            errors.append({"row": next((r["_row"] for r in rows if r["employee_id"] in loop), None), "employee_id": loop[0],
                           "message": "Reporting loop: " + " -> ".join(loop + [x])})

    # Changes (only when the file is valid enough to describe them).
    for r in rows:
        eid = r["employee_id"]
        u = by_name.get(eid)
        if u is None:
            changes.append({"row": r["_row"], "employee_id": eid, "name": r.get("name"), "kind": "new",
                            "details": [{"field": f, "from": None, "to": r.get(f) or None} for f in ("manager_id", *FIELDS) if r.get(f)]})
            continue
        if r["status"] == "inactive":
            if u.is_active:
                changes.append({"row": r["_row"], "employee_id": eid, "name": u.name, "kind": "remove", "details": []})
            continue
        rejoin = not u.is_active  # removed in BeOnTrack but active in the HR system: the HR system wins, and HR confirms it
        details = []
        cur_mgr = uname.get(u.manager_id, "")
        if r["manager_id"] != cur_mgr:
            details.append({"field": "manager_id", "from": cur_mgr or None, "to": r["manager_id"] or None})
        cur = {"name": u.name, "title": u.title or "", "department": dept_name.get(u.department_id, ""), "team": u.team or "",
               "location": u.location or "", "start_date": u.start_date.isoformat() if u.start_date else ""}
        for f in FIELDS:
            if r.get(f) and r[f] != cur[f]:  # a blank cell leaves the value unchanged
                details.append({"field": f, "from": cur[f] or None, "to": r[f]})
        if rejoin:
            changes.append({"row": r["_row"], "employee_id": eid, "name": u.name, "kind": "rejoin", "details": details})
        elif details:
            kind = "manager" if any(d["field"] == "manager_id" for d in details) else "update"
            changes.append({"row": r["_row"], "employee_id": eid, "name": u.name, "kind": kind, "details": details})

    in_file = {r["employee_id"] for r in rows}
    not_in_file = sorted(u.username for u in users if u.is_active and u.username not in in_file)
    if not_in_file:
        warnings.append(f"{len(not_in_file)} active people are not in the file and stay as they are: " + ", ".join(not_in_file[:8])
                        + (" ..." if len(not_in_file) > 8 else ""))
    errors.sort(key=lambda e: (e["row"] or 0))
    return {"errors": errors, "warnings": warnings, "changes": changes, "rows": len(rows), "_rows": rows}


def _summary(plan: dict, sha: str) -> dict:
    kinds = {k: sum(c["kind"] == k for c in plan["changes"]) for k in KINDS}
    return {"rows": plan["rows"], "file_sha256": sha, "counts": kinds, "changes": plan["changes"], "errors": plan["errors"],
            "warnings": plan["warnings"], "can_apply": not plan["errors"] and bool(plan["changes"])}


def preview(db: Session, caller: Caller, text: str) -> dict:
    _require_hr(caller)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    plan = _plan(db, caller, text)
    audit.record(db, caller.id, "hr.org_import_preview", "user", caller.id, rows=plan["rows"], errors=len(plan["errors"]),
                 changes=len(plan["changes"]), file_sha256=sha[:16])
    db.commit()
    return _summary(plan, sha)


def apply(db: Session, caller: Caller, text: str, expected_sha: str) -> dict:
    _require_hr(caller)
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if sha != expected_sha:
        raise HTTPException(409, "The file changed since the preview. Preview it again before applying.")
    plan = _plan(db, caller, text)
    if plan["errors"]:
        raise HTTPException(422, f"The file has {len(plan['errors'])} error(s). Fix them and preview again.")
    if not plan["changes"]:
        raise HTTPException(422, "Nothing to change")
    rows = {r["employee_id"]: r for r in plan["_rows"]}
    depts = {d.name: d.id for d in db.scalars(select(Department))}
    by_name = {u.username: u for u in db.scalars(select(User))}
    try:
        for c in plan["changes"]:  # 1. create new people (managers are linked in step 2)
            if c["kind"] == "new":
                r = rows[c["employee_id"]]
                u = User(username=c["employee_id"], name=r["name"], title=r.get("title") or None, department_id=depts.get(r.get("department")),
                         team=r.get("team") or None, location=r.get("location") or None,
                         start_date=date.fromisoformat(r["start_date"]) if r.get("start_date") else None, is_active=True)
                db.add(u)
                db.flush()
                by_name[u.username] = u
                audit.record(db, caller.id, "hr.person_add", "user", u.id, name=u.name, source="org_import")
        for c in plan["changes"]:  # 2. managers and other fields
            u = by_name[c["employee_id"]]
            r = rows[c["employee_id"]]
            if c["kind"] == "rejoin":
                u.is_active = True
                audit.record(db, caller.id, "hr.person_rejoin", "user", u.id, name=u.name, source="org_import")
            if c["kind"] == "remove":
                u.is_active = False
                audit.record(db, caller.id, "hr.person_remove", "user", u.id, name=u.name, source="org_import")
                continue
            for d in c["details"]:
                f, to = d["field"], d["to"]
                if f == "manager_id":
                    u.manager_id = by_name[to].id if to else None
                elif f == "department":
                    u.department_id = depts[to]
                elif f == "start_date":
                    u.start_date = date.fromisoformat(to)
                else:
                    setattr(u, f, to)
            if c["kind"] == "new" and u.manager_id:  # like HR's "add person": blank department or team follows the manager
                mgr = db.get(User, u.manager_id)
                u.department_id = u.department_id or mgr.department_id
                u.team = u.team or mgr.team
            if c["kind"] in ("manager", "update"):
                audit.record(db, caller.id, "hr.person_move" if c["kind"] == "manager" else "hr.person_update", "user", u.id, name=u.name,
                             source="org_import", changes={d["field"]: [d["from"], d["to"]] for d in c["details"]})
        audit.record(db, caller.id, "hr.org_import", "user", caller.id, file_sha256=sha[:16], rows=plan["rows"],
                     **{k: sum(x["kind"] == k for x in plan["changes"]) for k in KINDS})
        db.commit()
    except Exception:
        db.rollback()
        raise
    s = _summary(plan, sha)
    return {"applied": True, "counts": s["counts"], "changes": len(plan["changes"])}
