"""Adds the synthetic HR Jira project (HR-1 to HR-12) to the mock Jira fixture. Run once from the repo root:

    backend\\.venv\\Scripts\\python.exe scripts\\add_hr_jira_issues.py

Synthetic data only: fictional HR tasks for the BeOnTrack demo, assigned to Prerna Demo (acc-hr-prerna) and Mehak Demo
(acc-hr-mehak). Re-running replaces the HR issues instead of adding them twice.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "..", "backend", "data", "mock_jira", "conn_issues.json")

PRERNA = {"accountId": "acc-hr-prerna", "displayName": "Prerna Demo"}
MEHAK = {"accountId": "acc-hr-mehak", "displayName": "Mehak Demo"}


def doc(text: str) -> dict:
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def ts(day: str, hour: int = 10) -> str:
    return f"{day}T{hour:02d}:00:00.000+0000"


# key, summary, type, status, assignee, other person (comments), resolved (or None), updated, description, comment, hours logged
ISSUES = [
    (1, "Launch the Q4 2026 appraisal cycle announcement", "Task", "Done", PRERNA, MEHAK, "2026-10-05", "2026-10-05",
     "Send the cycle dates and the goal-setting deadline (9 October) to all employees and managers.",
     "Announcement sent to every team; the cycle guide is linked.", 3),
    (2, "Refresh the goal-setting guidelines for Q4", "Task", "Done", MEHAK, PRERNA, "2026-10-02", "2026-10-02",
     "Update the examples and the weights section so goals add up to 100%.",
     "Reviewed the new examples; approved for publishing.", 4),
    (3, "Send mid-quarter check-in reminders to all teams", "Task", "Done", MEHAK, PRERNA, "2026-11-13", "2026-11-13",
     "Remind managers to hold a check-in with each direct report by 13 November.",
     "Reminders sent; two teams asked for a short extension.", 2),
    (4, "Onboarding checklist for new joiners in DevOps", "Story", "Done", MEHAK, PRERNA, "2026-11-20", "2026-11-20",
     "Create a first-week checklist: accounts, buddy, first goals, and the appraisal cycle guide.",
     "Checklist used for the two November joiners.", 5),
    (5, "Plan calibration sessions with engineering managers", "Task", "In Progress", PRERNA, MEHAK, None, "2026-12-17",
     "Book one session per department after manager reviews are due (22 January 2027).",
     "Rooms booked for the week of 25 January; invites drafted.", 3),
    (6, "Managers not updated after an organisation CSV import", "Bug", "Done", PRERNA, MEHAK, "2026-12-08", "2026-12-08",
     "After an import, two people still showed their previous manager until the page was reloaded.",
     "Confirmed fixed: the chart refreshes after the import is applied.", 2),
    (7, "Review the employee data and AI notice with legal and privacy", "Task", "In Review", PRERNA, MEHAK, None, "2026-12-16",
     "The notice is a sample; real use needs HR, legal, privacy and security approval.",
     "Sent to legal and privacy for review; waiting for comments.", 2),
    (8, "Training: fair, evidence-based reviews for managers", "Story", "In Progress", PRERNA, MEHAK, None, "2026-12-15",
     "Run a one-hour session on common review biases and on checking each claim against its source.",
     "First session held for Development; QA and DevOps next.", 6),
    (9, "Self-appraisal window opening reminders", "Task", "Done", MEHAK, PRERNA, "2026-12-14", "2026-12-14",
     "Remind employees on 14 December that the self-appraisal window is open until 8 January 2027.",
     "Reminders sent in the app; email stays off for the demo.", 1),
    (10, "Clear the backlog of profile change requests", "Task", "Done", MEHAK, PRERNA, "2026-12-11", "2026-12-11",
     "Decide every waiting request for job titles, locations and photos.",
     "All waiting requests decided; two rejected with a reason.", 2),
    (11, "Archive records for Q4 leavers", "Task", "To Do", MEHAK, PRERNA, None, "2026-12-18",
     "Mark leavers in the organisation and keep their records and history.",
     "Waiting for the final leaver list from payroll.", 0),
    (12, "Update the HR documents for the annual FY 2026 cycle", "Task", "To Do", PRERNA, MEHAK, None, "2026-12-19",
     "Add the FY 2026 dates and the annual summary steps to the cycle guide.",
     "Draft outline agreed; writing starts in January.", 0),
]


def issue(n, summary, kind, status, who, other, resolved, updated, description, comment, hours):
    key = f"HR-{n}"
    worklogs = [{"author": who, "timeSpentSeconds": hours * 3600, "started": ts(updated, 9)}] if hours else []
    return {
        "key": key,
        "fields": {
            "summary": summary,
            "issuetype": {"name": kind},
            "status": {"name": status},
            "project": {"key": "HR"},
            "assignee": who,
            "resolutiondate": ts(resolved) if resolved else None,
            "updated": ts(updated),
            "description": doc(description),
            "comment": {"comments": [{"id": f"{key}-c1", "author": other, "body": doc(comment), "created": ts(updated, 11)}]},
            "worklog": {"worklogs": worklogs, "total": len(worklogs)},
        },
        "_watchers": [other["accountId"]],
        "_commenters": [other["accountId"]],
        "_worklog_authors": [who["accountId"]] if hours else [],
        "_status_changed_by": [who["accountId"]],
    }


def main() -> None:
    with open(FIXTURE, encoding="utf-8") as f:
        data = json.load(f)
    data["issues"] = [i for i in data["issues"] if not i["key"].startswith("HR-")] + [issue(*row) for row in ISSUES]
    if "HR-1 to HR-12" not in data["_note"]:
        data["_note"] += " The HR project (HR-1 to HR-12) holds synthetic HR team tasks for Prerna Demo and Mehak Demo."
    with open(FIXTURE, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"HR issues in the fixture: {sum(i['key'].startswith('HR-') for i in data['issues'])}; total issues: {len(data['issues'])}")


if __name__ == "__main__":
    main()
