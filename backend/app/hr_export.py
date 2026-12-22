"""HR downloads a submitted self-appraisal as one self-contained HTML file (open it in a browser, or print it to PDF).

The data is exactly what HR sees when it opens the employee record (services.hr_record), so the same access rules, reason and audit log apply:
HR only, never for the leadership team, and only once the employee has submitted. The download itself is audit-logged too.
"""
from html import escape

from fastapi import HTTPException
from sqlalchemy.orm import Session

from . import audit, services
from .goal_types import CONTRIBUTION_ROLES
from .security import Caller

_CSS = ("body{font:14px/1.5 system-ui,Segoe UI,sans-serif;color:#1b2a3a;max-width:900px;margin:32px auto;padding:0 20px}"
        "h1{margin:0 0 4px}h2{margin:28px 0 8px;border-bottom:1px solid #dde4ec;padding-bottom:4px}h3{margin:18px 0 4px}"
        ".muted{color:#5b6b7c}.goal{border:1px solid #e1e8f0;border-radius:8px;padding:10px 14px;margin:10px 0}"
        "table{border-collapse:collapse;width:100%;margin:6px 0}td,th{border-top:1px solid #eef2f6;padding:5px 8px;text-align:left;vertical-align:top}"
        "th{color:#5b6b7c;font-size:12px;text-transform:uppercase}code{background:#eef2f7;padding:1px 5px;border-radius:4px}"
        ".tag{display:inline-block;border:1px solid #cfd9e4;border-radius:999px;padding:0 8px;font-size:12px;margin-left:6px}")


def _t(x) -> str:
    return escape(str(x if x is not None else "—"))


def _roles(j: dict) -> str:
    keys = j.get("contribution_roles") or ([j["contribution_role"]] if j.get("contribution_role") else [])
    return ", ".join(CONTRIBUTION_ROLES.get(k, str(k).replace("_", " ").title()) for k in keys) or "—"


def appraisal_html(db: Session, caller: Caller, person_id: int, reason: str) -> tuple[str, str]:
    """(file name, HTML). Raises 409 until the employee has submitted."""
    rec = services.hr_record(db, caller, person_id, reason)  # checks HR, the reason and leadership, and audit-logs the opening
    ap = rec.get("appraisal")
    if rec.get("profile_only") or not ap or ap["status"] != "submitted":
        raise HTTPException(409, "The self-appraisal can be downloaded once the employee has submitted it")
    p, rv = rec["person"], rec.get("review")
    out = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Self-appraisal · {_t(p['name'])} · {_t(rec['cycle'])}</title><style>{_CSS}</style></head><body>",
           f"<h1>Self-appraisal · {_t(p['name'])}</h1>",
           f"<p class='muted'>{_t(p.get('title'))} · manager {_t(p.get('manager'))} · cycle {_t(rec['cycle'].replace('-', ' '))} · submitted, version {_t(ap['version'])}</p>",
           "<p class='muted'>Synthetic demo data. Downloaded by HR for: " + _t(reason) + ". The AI never rates; any rating below was entered by the manager.</p>"]
    if ap.get("summary"):
        out.append(f"<h2>Summary</h2><p>{_t(ap['summary'])}</p>")
    out.append("<h2>Goals, evidence and approvals</h2>")
    claims = {g["goal_id"]: g for g in ap["goals"]}
    for g in rec["goals"]:
        out.append(f"<div class='goal'><h3>{_t(g['title'])}<span class='tag'>{_t(g['category'])}</span><span class='tag'>{_t(g['weight'])} weightage</span>"
                   f"<span class='tag'>{_t(str(g['status']).replace('_', ' '))}</span></h3>")
        if g["jira"]:
            out.append("<table><tr><th>Issue</th><th>Work</th><th>Effort</th><th>Manager</th></tr>")
            for j in g["jira"]:
                note = f"<div class='muted'>{_t(j['description'])}</div>" if j.get("description") else ""
                note += f"<div class='muted'>Note: {_t(j['contribution_note'])}</div>" if j.get("contribution_note") else ""
                comment = f"<div class='muted'>{_t(j['manager_comment'])}</div>" if j.get("manager_comment") else ""
                out.append(f"<tr><td><code>{_t(j['key'])}</code> {_t(j['summary'])}<div class='muted'>{_t(j['status'])}</div></td>"
                           f"<td>{_t(_roles(j))}{note}</td><td>{_t(str(j.get('effort') or '—').title())}</td>"
                           f"<td>{_t(str(j.get('approval_status') or '—').replace('_', ' '))}{comment}</td></tr>")
            out.append("</table>")
        else:
            out.append("<p class='muted'>No Jira work linked.</p>")
        ag = claims.get(g["id"])
        if ag:
            out.append(f"<p><b>Outcome:</b> {_t(str(ag['outcome']).replace('_', ' '))}</p>")
            for c in ag["claims"]:
                refs = " ".join(f"<code>{_t(r)}</code>" for r in c["evidence_refs"])
                out.append(f"<p>{_t(c['text'])} {refs}<span class='tag'>{_t(str(c['source_type']).replace('_', ' '))}</span>"
                           f"{'<span class=tag>unverified</span>' if c['label'] == 'unverified' else ''}</p>")
        out.append("</div>")
    if ap.get("questions"):
        out.append("<h2>Questions for the manager</h2><ul>" + "".join(f"<li>{_t(q if isinstance(q, str) else q.get('text', q))}</li>" for q in ap["questions"]) + "</ul>")
    out.append("<h2>Manager review</h2>")
    if rv:
        out.append(f"<p>Status: {_t(str(rv['status']).replace('_', ' '))}{' · acknowledged by the employee' if rv.get('acknowledged') else ''}</p>"
                   f"<p>Rating (entered by the manager): {_t(rv.get('rating') or 'none entered')}</p><p>{_t(rv.get('feedback') or 'No feedback yet.')}</p>")
    else:
        out.append("<p class='muted'>No review yet.</p>")
    out.append("</body></html>")
    audit.record(db, caller.id, "hr.record_download", "user", person_id, reason=reason, cycle=rec["cycle"])
    db.commit()
    safe = "".join(c if c.isalnum() else "-" for c in p["name"]).strip("-").lower()
    return f"self-appraisal-{safe}-{rec['cycle'].lower()}.html", "".join(out)
