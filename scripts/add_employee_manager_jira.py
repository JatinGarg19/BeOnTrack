"""Adds 21 synthetic CONN issues for the employee (Amit, acc-employee) and the manager (Anshul, acc-manager).

  5 issues both of them worked on (the employee does the work, the manager reviews, comments or logs time),
  8 issues only the employee worked on (the manager has no input),
  8 issues only the manager worked on (meetings, planning, interviews: the employee has nothing to do with them).

Run once:  backend\\.venv\\Scripts\\python.exe scripts\\add_employee_manager_jira.py
Re-running replaces CONN-222 to CONN-242 with the same issues (fixed seed). Synthetic data only; no real work items.
"""
import json
import os
import random

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "data", "mock_jira", "conn_issues.json")
EMP, MGR = "acc-employee", "acc-manager"
NAMES = {EMP: "Employee Demo", MGR: "Manager Demo", "acc-sam": "Sam Demo", "acc-priya": "Priya Demo", "acc-leo": "Leo Demo"}
FIRST, LAST = 222, 242


def ts(day: str, hour: int = 10) -> str:
    return f"{day}T{hour:02d}:00:00.000+0000"


def doc(text: str) -> dict:
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def person(acc: str) -> dict:
    return {"accountId": acc, "displayName": NAMES[acc]}


def issue(n, summary, kind, status, assignee, start, end, comments, logs, desc, prs=None, history=None, extra=None):
    """start/end are 'YYYY-MM-DD'; comments are (account, text, day offset 0..); logs are (account, hours, day)."""
    key = f"CONN-{n}"
    done = status == "Done"
    cs = [{"id": f"{key}-c{i + 1}", "author": person(a), "body": doc(t), "created": ts(d, 9 + i)} for i, (a, t, d) in enumerate(comments)]
    wl = [{"author": person(a), "timeSpentSeconds": int(h * 3600), "started": ts(d, 10)} for a, h, d in logs]
    steps = history or ([(start, assignee, "To Do", "In Progress")] + ([(end, assignee, "In Progress", "Done")] if done else []))
    hist = [{"created": ts(d, 11), "author": {"accountId": a}, "items": [{"field": "status", "fromString": f, "toString": t}]} for d, a, f, t in steps]
    rec = {"key": key,
           "fields": {"summary": summary, "issuetype": {"name": kind}, "status": {"name": status}, "project": {"key": "CONN"},
                      "assignee": person(assignee), "resolutiondate": ts(end, 11) if done else None, "updated": ts(end, 12),
                      "description": doc(desc), "comment": {"comments": cs, "total": len(cs)}, "worklog": {"worklogs": wl, "total": len(wl)}},
           "changelog": {"histories": hist}, "_pull_requests": prs or []}
    rec["_commenters"] = sorted({a for a, _, _ in comments})
    rec["_worklog_authors"] = sorted({a for a, _, _ in logs})
    rec["_status_changed_by"] = sorted({a for _, a, _, _ in steps})
    if extra:
        rec.update(extra)
    return rec


def pr(acc, adds, dels, rounds, days):
    return {"author": acc, "additions": adds, "deletions": dels, "reviewRounds": rounds, "daysOpen": days}


def build() -> list[dict]:
    rng = random.Random(222)
    out = []
    # ---- 5 issues both of them worked on: the employee delivers, the manager reviews, comments and logs review time
    out += [
        issue(222, "SSO login fails when the identity provider clock drifts", "Bug", "Done", EMP, "2026-11-30", "2026-12-04",
              [(EMP, "Taking this one; reproduced the failure with a skewed clock.", "2026-11-30"), (MGR, "Please add a tolerance window and a test, then I will review.", "2026-12-01"),
               (EMP, "Patched the token check with a 2 minute tolerance, added a regression test and merged the PR.", "2026-12-03"), (MGR, "Reviewed and verified on staging. Looks good.", "2026-12-04")],
              [(EMP, 6, "2026-12-01"), (EMP, 3, "2026-12-03"), (MGR, 1, "2026-12-04")], "Users are logged out when the identity provider clock differs from ours by more than a few seconds.",
              [pr(EMP, 140, 32, 2, 3)], history=[("2026-11-30", EMP, "To Do", "In Progress"), ("2026-12-03", EMP, "In Progress", "In Review"), ("2026-12-04", MGR, "In Review", "Done")]),
        issue(223, "Add audit trail export for connector sync runs", "Story", "In Review", EMP, "2026-12-07", "2026-12-18",
              [(EMP, "Starting with the export format; sharing the design in the doc.", "2026-12-07"), (MGR, "Design reviewed. Keep the export read-only and add the run id.", "2026-12-09"),
               (EMP, "Added the CSV export and tests; pull request is up for review.", "2026-12-17")],
              [(EMP, 8, "2026-12-09"), (EMP, 6, "2026-12-14"), (EMP, 4, "2026-12-17"), (MGR, 2, "2026-12-18")], "Compliance asks for a downloadable record of every sync run.",
              [pr(EMP, 420, 60, 3, 4)], history=[("2026-12-07", EMP, "To Do", "In Progress"), ("2026-12-17", EMP, "In Progress", "In Review")]),
        issue(224, "Security review: rotate connector service credentials", "Task", "Done", EMP, "2026-11-16", "2026-11-24",
              [(EMP, "Rotated the credentials and updated the secret references in the config.", "2026-11-20"), (MGR, "Checked the rotation log and approved the change.", "2026-11-24")],
              [(EMP, 3, "2026-11-20"), (MGR, 1, "2026-11-24")], "Quarterly rotation of the service credentials used by the connectors.",
              history=[("2026-11-16", EMP, "To Do", "In Progress"), ("2026-11-20", EMP, "In Progress", "In Review"), ("2026-11-24", MGR, "In Review", "Done")]),
        issue(225, "Connector health dashboard: set alert thresholds", "Story", "In Progress", EMP, "2026-12-10", "2026-12-19",
              [(EMP, "Drafted thresholds for error rate and latency from last month's data.", "2026-12-11"), (MGR, "Make the error-rate alert page after 5 minutes, not 1. Otherwise fine.", "2026-12-14"),
               (EMP, "Updated the thresholds and the runbook links.", "2026-12-18")],
              [(EMP, 5, "2026-12-11"), (EMP, 4, "2026-12-16"), (MGR, 1, "2026-12-14")], "Define which health signals raise an alert and who is paged.", [pr(EMP, 96, 20, 1, 2)]),
        issue(226, "Duplicate records created when a sync is retried", "Bug", "Done", EMP, "2026-12-01", "2026-12-09",
              [(EMP, "Reproduced: the retry re-sends the batch without an idempotency key.", "2026-12-02"), (MGR, "Good find. Please also check the nightly job.", "2026-12-03"),
               (EMP, "Fixed the retry to use the batch id, added tests for both paths and merged.", "2026-12-08")],
              [(EMP, 5, "2026-12-02"), (EMP, 4, "2026-12-08"), (MGR, 1, "2026-12-03")], "Customers see two copies of a record after a network error.",
              [pr(EMP, 210, 85, 2, 5)], history=[("2026-12-01", EMP, "To Do", "In Progress"), ("2026-12-08", EMP, "In Progress", "In Review"), ("2026-12-09", EMP, "In Review", "Done")]),
    ]
    # ---- 8 issues only the employee worked on (no input from the manager)
    solo = [
        (227, "Pagination skips the last page in the HR connector", "Bug", "Done", "2026-10-12", "2026-10-16", "Patched the page cursor, added a regression test and merged the PR.", 4, [pr(EMP, 64, 18, 1, 2)]),
        (228, "Upgrade the connector SDK to the latest minor version", "Task", "Done", "2026-10-26", "2026-10-29", "Updated the dependency, fixed two deprecation warnings and merged.", 5, [pr(EMP, 38, 41, 1, 2)]),
        (229, "Add retry back-off with jitter for 429 responses", "Story", "In Progress", "2026-12-08", "2026-12-18", "Implemented back-off with jitter; adding tests for the retry limits.", 9, [pr(EMP, 180, 25, 1, 3)]),
        (230, "Timeout is not applied to webhook delivery", "Bug", "Done", "2026-11-09", "2026-11-12", "Set the request timeout from config, added a test and merged the PR.", 3, [pr(EMP, 52, 9, 1, 2)]),
        (231, "Add unit tests for schema mapper edge cases", "Task", "Done", "2026-11-17", "2026-11-20", "Added tests for null, empty and nested fields; all pass in the pipeline.", 6, [pr(EMP, 230, 4, 1, 2)]),
        (232, "Cache connector metadata to cut start-up time", "Story", "In Review", "2026-12-02", "2026-12-16", "Added an in-memory cache with expiry; pull request open for review.", 10, [pr(EMP, 310, 70, 2, 5)]),
        (233, "Fix flaky integration test for token refresh", "Task", "Done", "2026-12-04", "2026-12-07", "Replaced the fixed sleep with a wait on the refresh event; ran it 50 times green.", 2, [pr(EMP, 22, 14, 1, 1)]),
        (234, "Misleading error message when the API key expires", "Bug", "To Do", "2026-12-17", "2026-12-18", "Picked up; will reword the message and add the expiry date.", 1, []),
    ]
    for n, summ, kind, status, s, e, last, hours, prs in solo:
        todo = status == "To Do"
        cm = [(EMP, "Taking this one; looking at the logs first.", s)] + ([] if todo else [(EMP, last, e)])
        lg = [] if (todo or n in (231,)) else [(EMP, hours, s), (EMP, max(1, hours // 2), e)]
        hist = [] if todo else None
        out.append(issue(n, summ, kind, status, EMP, s, e, cm, lg, f"{summ}. Raised by the connector team.", prs, history=hist))
    # ---- 8 issues only the manager worked on: meetings, planning, interviews (the employee has nothing to do with them)
    mgr = [
        (235, "Sprint planning meeting: connector team, sprint 24", "Done", "2026-11-02", "2026-11-02", "Meeting held; sprint goal and capacity agreed. Notes shared with the team.", 2),
        (236, "Quarterly roadmap review with product and support", "Done", "2026-11-12", "2026-11-12", "Roadmap reviewed; priorities for Q1 agreed with product.", 3),
        (237, "1:1 meetings with the team: December round", "Done", "2026-12-07", "2026-12-11", "All 1:1s held; follow-ups noted in each person's page.", 6),
        (238, "Interview panel: senior backend engineer", "Done", "2026-11-23", "2026-11-25", "Two interview rounds done; feedback submitted to the hiring manager.", 4),
        (239, "Release go/no-go meeting for connector 4.2", "Done", "2026-12-03", "2026-12-03", "Go decision taken; rollback plan confirmed with operations.", 1),
        (240, "Customer escalation call: onboarding delays", "Done", "2026-12-09", "2026-12-09", "Call held with the customer; plan and owners agreed; follow-up date set.", 2),
        (241, "Budget and capacity planning for Q1 2027", "In Progress", "2026-12-14", "2026-12-18", "Drafted the capacity plan; waiting for finance numbers.", 5),
        (242, "Retrospective facilitation: November release", "Done", "2026-11-27", "2026-11-27", "Retrospective facilitated; three improvement actions agreed.", 2),
    ]
    for n, summ, status, s, e, last, hours in mgr:
        done = status == "Done"
        others = {235: "acc-sam", 236: "acc-priya", 238: "acc-leo", 240: "acc-sam"}.get(n)
        cm = [(MGR, "Scheduled and agenda shared.", s), (MGR, last, e)] + ([(others, "Thanks, notes received.", e)] if others else [])
        lg = [(MGR, hours, s)] + ([(MGR, 1, e)] if s != e else [])
        out.append(issue(n, summ, "Task" if n != 241 else "Story", status, MGR, s, e, cm, lg, f"{summ}. Management work, no code change.", [],
                         history=[(s, MGR, "To Do", "In Progress")] + ([(e, MGR, "In Progress", "Done")] if done else [])))
    return out


def main():
    data = json.load(open(PATH, encoding="utf-8"))
    keep = [i for i in data["issues"] if not (i["key"].startswith("CONN-") and FIRST <= int(i["key"].split("-")[1]) <= LAST)]
    new = build()
    data["issues"] = keep + new
    json.dump(data, open(PATH, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"{len(new)} issues added (CONN-{FIRST}..CONN-{LAST}); {len(data['issues'])} issues in total")


if __name__ == "__main__":
    main()
