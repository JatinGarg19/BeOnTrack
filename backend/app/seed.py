"""Seeds synthetic demo data. Run: python -m app.seed --reset

Every name, goal and number here is fictional. Never import real people, customers or work items.
Demo clock: Monday 21 December 2026. Q4 2026 self-appraisal window: 14 December 2026 - 8 January 2027.

The demo company (68 people):
- Leadership: Executive Demo (COO) with Victor Demo (CTO) and Nora Demo (Chief Customer Officer).
- Development (Dev and QA teams), CS/PS, IT, HR, Sales & Marketing: each has a named head and 2-4 named employees;
  the rest of each department is numbered filler ("Development Demo 7") so the HR and company totals are realistic.
- Employee Demo: 6 goals across the 4 goal types (weights 40 / 30 / 15 / 15), 7 linked Jira issues, 3 non-Jira contributions,
  no self-appraisal draft yet (drafted live in the demo);
  unlinked this week: CONN-129, CONN-130; CONN-133 is the planted injection.
- Manager Demo's team: Priya (submitted, review in progress), Kai (submitted), Sam (draft), Employee and Leo (not started).
- Company: 40 self-appraisals submitted, 22 manager reviews done, 9 acknowledged. HR (4) and Leadership (3) are under 5,
  so dashboards hide their team rows.
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta

from .config import settings
from .db import ensure_schema, Base, engine, session
from .goal_types import FROM_OLD_CATEGORY, GOAL_TYPES
from .jira_adapter.mapping import to_snapshot
from .models import (AppraisalClaim, AuditLog, Department, Goal, GoalJiraLink, GoalProgress, GoalTypeRow, JiraIssueSnapshot, ManagerReview,
                     Reminder, ReviewCycle, SelfAppraisal, User)

# department: (people, submitted, reviewed, acknowledged). Totals: 68 / 40 / 22 / 9.
TEAM_TARGETS = {
    "Leadership": (3, 0, 0, 0),
    "Development": (30, 18, 11, 4),
    "CS/PS": (12, 9, 4, 2),
    "IT": (8, 4, 2, 1),
    "HR": (4, 2, 1, 0),
    "Sales & Marketing": (11, 7, 4, 2),
}

# Numbered filler per department: (team, title) pairs used in turn.
FILLER_ROLES = {
    "Development": [("Dev", "Software Engineer"), ("Dev", "Software Engineer"), ("QA", "QA Engineer")],
    "CS/PS": [("Customer Success", "Customer Success Manager"), ("Professional Services", "Implementation Consultant")],
    "IT": [("Infrastructure", "Systems Engineer"), ("Service desk", "IT Support Specialist")],
    "HR": [("People operations", "HR Coordinator")],
    "Sales & Marketing": [("Sales", "Account Executive"), ("Marketing", "Marketing Executive")],
    "Leadership": [("Leadership", "Director")],
}
LOCATIONS = ["London", "Bengaluru", "Pune", "Dallas", "Remote"]

# Goal templates per department: (category, title, success criteria).
DEPT_GOALS = {
    "Development": [
        ("Future Goals", "Deliver the badge-sync v2 integration", "Released to two pilot customers with no Sev-1 issues.", ("Pilot customers live", "", 0, 2)),
        ("Quality and reliability", "Raise automated test coverage of the connector SDK", "Coverage above 80% with flaky tests quarantined.", ("Test coverage", "%", 55, 80)),
        ("Technical development and engineering excellence", "Reduce build time of the main pipeline", "Median CI run under 12 minutes.", ("Median CI run", "min", 20, 12)),
        ("Process improvement", "Improve code review turnaround", "Median review wait under one working day.", ("Median review wait", "hours", 30, 8)),
        ("Learning and development", "Complete the cloud security learning path", "All modules passed.", ("Modules passed", "", 0, 6)),
        ("Leadership, mentoring and collaboration", "Mentor a new joiner through their first release", "The new joiner ships a change independently.", ("Release milestones reached", "", 0, 4)),
    ],
    "CS/PS": [
        ("Customer and operational impact", "Raise onboarding satisfaction for new customers", "Average onboarding survey score of 4.5 out of 5.", ("Onboarding survey score", "/5", 3.9, 4.5)),
        ("Delivery and project outcomes", "Deliver two professional-services implementations on schedule", "Both go-lives on the agreed date.", ("Go-lives on schedule", "", 0, 2)),
        ("Process improvement", "Cut average ticket resolution time", "Median resolution under 2 working days.", ("Median resolution time", "days", 4, 2)),
        ("Learning and development", "Earn the product administrator certification", "Certificate earned.", ("Exam modules passed", "", 0, 5)),
        ("Leadership, mentoring and collaboration", "Run monthly customer health reviews with Sales", "Reviews held for the top-20 accounts.", ("Accounts reviewed", "", 0, 20)),
    ],
    "IT": [
        ("Delivery and project outcomes", "Complete the laptop refresh for 40 staff", "All 40 devices replaced and old devices wiped.", ("Devices replaced", "", 0, 40)),
        ("Quality and reliability", "Patch critical vulnerabilities within 14 days", "95% of critical patches applied inside the target.", ("Critical patches inside 14 days", "%", 70, 95)),
        ("Future Goals", "Move file shares to managed cloud storage", "All team shares migrated; old shares read-only.", ("Shares migrated", "", 0, 12)),
        ("Customer and operational impact", "Improve service-desk first-contact resolution", "First-contact resolution above 70%.", ("First-contact resolution", "%", 55, 70)),
        ("Learning and development", "Complete the identity and access management course", "Course passed.", ("Modules passed", "", 0, 5)),
    ],
    "HR": [
        ("Delivery and project outcomes", "Launch the Q4 2026 appraisal cycle on time", "Cycle opened on 14 December with guidance published.", ("Launch steps done", "", 0, 6)),
        ("Process improvement", "Shorten time-to-hire for engineering roles", "Median time-to-hire under 35 days.", ("Median time-to-hire", "days", 48, 35)),
        ("Leadership, mentoring and collaboration", "Train managers on fair, evidence-based reviews", "Every people manager attends one session.", ("Managers trained", "", 0, 14)),
        ("Customer and operational impact", "Improve new-joiner onboarding feedback", "Average 30-day feedback of 4.3 out of 5.", ("30-day feedback score", "/5", 3.8, 4.3)),
        ("Learning and development", "Complete an employment-law refresher", "Refresher completed.", ("Modules completed", "", 0, 3)),
    ],
    "Sales & Marketing": [
        ("Customer and operational impact", "Grow qualified pipeline for the connector add-on", "Q4 qualified-pipeline target met.", ("Qualified pipeline", "k USD", 0, 900)),
        ("Future Goals", "Launch the winter product campaign", "Campaign live with a landing page and three webinars.", ("Webinars delivered", "", 0, 3)),
        ("Process improvement", "Improve demo-to-close conversion", "Conversion up on the Q3 baseline.", ("Demo-to-close conversion", "%", 18, 25)),
        ("Leadership, mentoring and collaboration", "Run joint account plans with CS/PS", "Plans agreed for the top-10 accounts.", ("Account plans agreed", "", 0, 10)),
        ("Learning and development", "Complete the solution-selling course", "Course completed.", ("Modules completed", "", 0, 4)),
    ],
    "Leadership": [
        ("Delivery and project outcomes", "Deliver the FY2026 operating plan", "Plan milestones met for Q4.", ("Q4 plan milestones met", "", 0, 8)),
        ("Leadership, mentoring and collaboration", "Run quarterly town halls", "Town hall held and the Q&A published.", ("Town hall steps done", "", 0, 3)),
        ("Customer and operational impact", "Lift customer retention", "Gross retention at or above target.", ("Gross retention", "%", 88, 92)),
    ],
}

STAGES = ["none", "draft", "submitted", "reviewed", "acknowledged"]


# ---- Past cycles ----
# The closed cycles HR can choose on the Cycle dashboard. They hold no goals or appraisals yet, so their figures are zero.
PAST_CYCLES = [
    ("Q1-2026", "QUARTERLY", date(2026, 1, 1), date(2026, 3, 31)),
    ("Q2-2026", "QUARTERLY", date(2026, 4, 1), date(2026, 6, 30)),
    ("Q3-2026", "QUARTERLY", date(2026, 7, 1), date(2026, 9, 30)),
    ("FY-2025", "ANNUAL", date(2025, 1, 1), date(2025, 12, 31)),
    ("FY-2024", "ANNUAL", date(2024, 1, 1), date(2024, 12, 31)),
]


def past_cycles() -> list[ReviewCycle]:
    out = []
    for code, kind, start, end in PAST_CYCLES:
        window_open = end - timedelta(days=14) if kind == "QUARTERLY" else end + timedelta(days=4)
        window_close = end + timedelta(days=9) if kind == "QUARTERLY" else end + timedelta(days=29)
        out.append(ReviewCycle(code=code, cycle_type=kind, start_date=start, end_date=end, window_open=window_open, window_close=window_close,
                               milestones=[{"label": "Goals agreed", "date": (start + timedelta(days=8)).isoformat()},
                                           {"label": "Check-in", "date": (start + (end - start) / 2).isoformat()},
                                           {"label": "Self-appraisal", "date": window_open.isoformat(), "end": window_close.isoformat()},
                                           {"label": "Manager review", "date": (window_close + timedelta(days=14)).isoformat(), "by": True},
                                           {"label": "Acknowledge", "date": (window_close + timedelta(days=21)).isoformat(), "by": True}]))
    return out


def seed(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(engine())
    ensure_schema()
    db = session()
    if db.query(User).count():
        print("Data already present; use --reset to recreate.")
        db.close()
        return

    # Master data: the four goal types (labels and guidance).
    db.add_all(GoalTypeRow(key=t["key"], label=t["label"], hint=t["hint"], sort_order=n) for n, t in enumerate(GOAL_TYPES))
    db.flush()

    with open(settings().mock_jira_file, encoding="utf-8") as f:
        fixture = {i["key"]: i for i in json.load(f)["issues"]}

    depts = {n: Department(name=n) for n in TEAM_TARGETS}
    db.add_all(depts.values())
    db.flush()
    members: dict[str, list[User]] = {n: [] for n in TEAM_TARGETS}

    def user(username, name, dept, manager=None, jira=None, title=None, team=None, location="London", start=date(2022, 4, 4), **flags):
        u = User(username=username, name=name, department_id=depts[dept].id, manager_id=manager.id if manager else None,
                 jira_account_id=jira, title=title, team=team, location=location, start_date=start, **flags)
        db.add(u)
        db.flush()
        members[dept].append(u)
        return u

    # ---- named people: leadership and department heads ----
    exe = user("executive.demo", "Executive Demo", "Leadership", title="Chief Operating Officer", team="Leadership",
               start=date(2019, 3, 4), is_executive=True)
    cto = user("victor.demo", "Victor Demo", "Leadership", exe, title="Chief Technology Officer", team="Leadership",
               location="Bengaluru", start=date(2020, 1, 13))
    cco = user("nora.demo", "Nora Demo", "Leadership", exe, title="Chief Customer Officer", team="Leadership",
               location="Dallas", start=date(2020, 6, 1))

    rahul = user("rahul.demo", "Rahul Demo", "Development", cto, title="Head of Development", team="Development",
                 location="Bengaluru", start=date(2020, 9, 7))
    mgr = user("manager.demo", "Manager Demo", "Development", rahul, jira="acc-manager", title="Engineering Manager, Dev and QA",
               team="Dev", start=date(2021, 2, 15))
    emp = user("employee.demo", "Employee Demo", "Development", mgr, jira="acc-employee", title="Software Engineer", team="Dev",
               start=date(2023, 5, 8))
    priya = user("priya.demo", "Priya Demo", "Development", mgr, jira="acc-priya", title="Senior Software Engineer", team="Dev",
                 location="Pune", start=date(2021, 11, 1))
    leo = user("leo.demo", "Leo Demo", "Development", mgr, jira="acc-leo", title="Software Engineer", team="Dev",
               location="Remote", start=date(2024, 1, 15))
    kai = user("kai.demo", "Kai Demo", "Development", mgr, jira="acc-kai", title="QA Engineer", team="QA",
               location="Bengaluru", start=date(2022, 8, 22))
    sam = user("sam.demo", "Sam Demo", "Development", mgr, jira="acc-sam", title="QA Engineer", team="QA",
               location="Pune", start=date(2025, 3, 3))

    nina = user("nina.demo", "Nina Demo", "CS/PS", cco, title="CS/PS Manager", team="CS/PS", location="Dallas", start=date(2021, 4, 12))
    omar = user("omar.demo", "Omar Demo", "CS/PS", nina, title="Customer Success Lead", team="Customer Success", location="Dallas",
                start=date(2022, 1, 10))
    lena = user("lena.demo", "Lena Demo", "CS/PS", nina, title="Professional Services Consultant", team="Professional Services",
                start=date(2023, 2, 6))
    ravi = user("ravi.demo", "Ravi Demo", "CS/PS", nina, title="Support Engineer", team="Customer Success", location="Pune",
                start=date(2024, 6, 3))

    tom = user("tom.demo", "Tom Demo", "IT", cto, title="IT Manager", team="IT", start=date(2020, 11, 2))
    aisha = user("aisha.demo", "Aisha Demo", "IT", tom, title="Systems Administrator", team="Infrastructure", location="Bengaluru",
                 start=date(2022, 9, 5))
    ben = user("ben.demo", "Ben Demo", "IT", tom, title="IT Support Specialist", team="Service desk", start=date(2025, 1, 6))

    hr = user("hr.demo", "HR Demo", "HR", exe, title="Head of People", team="HR", start=date(2020, 3, 2), is_hr=True)
    grace = user("grace.demo", "Grace Demo", "HR", hr, title="HR Generalist", team="People operations", start=date(2022, 5, 16))
    ivan = user("ivan.demo", "Ivan Demo", "HR", hr, title="Talent Acquisition Partner", team="Talent", location="Pune",
                start=date(2023, 9, 11))

    sofia = user("sofia.demo", "Sofia Demo", "Sales & Marketing", exe, title="Sales and Marketing Manager", team="Sales & Marketing",
                 location="Dallas", start=date(2021, 7, 5))
    marco = user("marco.demo", "Marco Demo", "Sales & Marketing", sofia, title="Account Executive", team="Sales", start=date(2022, 3, 21))
    ella = user("ella.demo", "Ella Demo", "Sales & Marketing", sofia, title="Marketing Specialist", team="Marketing",
                start=date(2023, 10, 2))
    noah = user("noah.demo", "Noah Demo", "Sales & Marketing", sofia, title="Sales Development Representative", team="Sales",
                location="Dallas", start=date(2025, 5, 12))

    q4 = ReviewCycle(code="Q4-2026", cycle_type="QUARTERLY", start_date=date(2026, 10, 1), end_date=date(2026, 12, 31),
                     window_open=date(2026, 12, 14), window_close=date(2027, 1, 8),
                     milestones=[{"label": "Goals agreed", "date": "2026-10-09"}, {"label": "Check-in", "date": "2026-11-13"},
                                 {"label": "Self-appraisal", "date": "2026-12-14", "end": "2027-01-08"},
                                 {"label": "Manager review", "date": "2027-01-22", "by": True},
                                 {"label": "Acknowledge", "date": "2027-01-29", "by": True}])
    fy = ReviewCycle(code="FY-2026", cycle_type="ANNUAL", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
                     window_open=date(2027, 1, 4), window_close=date(2027, 1, 29))
    db.add_all([q4, fy])
    db.flush()
    db.add_all(past_cycles())  # Q1-Q3 2026, FY 2025 and FY 2024 for HR's cycle switch; no goals or appraisals yet
    db.flush()

    def goal(owner, title, category, weight, status, criteria, metric=None, history=()):
        """metric = (what is measured, unit, baseline, target); history = [(when, actual value, note), ...] oldest first."""
        g = Goal(cycle_id=q4.id, owner_id=owner.id, manager_id=owner.manager_id, title=title, weight=weight, status=status,
                 category=FROM_OLD_CATEGORY.get(category, category),  # the four goal types (goal_types.py)
                 success_criteria=criteria)
        if metric:
            g.metric_label, g.metric_unit, g.metric_start, g.metric_target = metric[0], metric[1] or None, metric[2], metric[3]
        db.add(g)
        db.flush()
        for when, value, note in history:
            db.add(GoalProgress(goal_id=g.id, value=value, note=note, recorded_by=owner.id, recorded_at=when))
            db.add(AuditLog(actor_id=owner.id, action="goal.progress", entity_type="goal", entity_id=g.id,
                            detail={"value": value, "previous": g.metric_current, "unit": metric[1]}, created_at=when))
            g.metric_current, g.metric_updated_at = value, when
        return g

    snaps = {}

    def link(g, key, role, note="", at=None, weightage=None, approval=None, comment=None):
        if key not in snaps:
            issue = fixture[key]
            if issue.get("_resolved_before"):  # reopened since it was linked: store the snapshot as it was when linked
                issue = {**issue, "fields": {**issue["fields"], "status": {"name": "Done"}, "resolutiondate": issue["_resolved_before"],
                                             "updated": issue["_resolved_before"]}}
            fields, flagged = to_snapshot(issue)
            s = JiraIssueSnapshot(issue_key=key, project_key=fields["project_key"], fields=fields, flagged_reason=flagged,
                                  fetched_at=datetime(2026, 12, 21, 9, 5))
            db.add(s)
            db.flush()
            snaps[key] = s
        when = at or datetime(2026, 12, 14, 9, 0)
        db.add(GoalJiraLink(goal_id=g.id, snapshot_id=snaps[key].id, linked_by=g.owner_id, contribution_role=role, contribution_note=note,
                            created_at=when, linked_as_done=bool(snaps[key].fields.get("resolved")),
                            weightage=weightage, employee_weightage=weightage, approval_status=approval or "pending", manager_comment=comment,
                            approved_by=mgr.id if approval else None, approved_at=when if approval else None))
        db.add(AuditLog(actor_id=g.owner_id, action="goal.jira_link", entity_type="goal", entity_id=g.id,
                        detail={"issue_key": key, "role": role}, created_at=when))

    def appraisal(owner, status, version, summary, submitted_at=None):
        a = SelfAppraisal(cycle_id=q4.id, employee_id=owner.id, status=status, version=version, summary=summary, questions=[],
                          submitted_at=submitted_at)
        db.add(a)
        db.flush()
        return a

    def claim(a, g, text, refs, source="jira_snapshot"):
        db.add(AppraisalClaim(appraisal_id=a.id, goal_id=g.id, claim_text=text, source_type=source if refs else "ai_suggestion",
                              evidence_refs=refs, label="verified" if refs else "unverified"))

    # ---- Employee Demo: the live demo user ----
    e1 = goal(emp, "Improve connector reliability and reduce recurring integration issues", "Quality and reliability", 40, "active",
              "Retry and compatibility fixes shipped; integration tests cover timeouts and rate limits.",
              ("Recurring integration incidents per month", "", 12, 3),
              [(datetime(2026, 11, 9, 9, 12), 9, "Retries with back-off are live."),
               (datetime(2026, 11, 23, 9, 7), 7, "Start-up failure fixed."),
               (datetime(2026, 12, 14, 9, 7), 6, "Timeout and rate-limit tests now run in CI.")])
    e2 = goal(emp, "Share connector knowledge across the team", "Leadership, mentoring and collaboration", 15, "active",
              "Knowledge guide published; one new team member mentored.",
              ("Team members trained on connectors", "", 0, 4),
              [(datetime(2026, 11, 16, 9, 3), 1, "First session with Sam Demo."),
               (datetime(2026, 12, 14, 9, 10), 3, "Sam Demo and two QA engineers trained.")])
    e3 = goal(emp, "Complete the REST API security learning path", "Learning and development", 10, "completed",
              "All three modules and the final assessment passed.",
              ("Modules and assessment passed", "", 0, 4),
              [(datetime(2026, 11, 2, 9, 0), 2, ""), (datetime(2026, 12, 7, 9, 3), 4, "Final assessment passed.")])
    e4 = goal(emp, "Reduce connector setup time with a configuration checklist", "Process improvement", 15, "at_risk",
              "Checklist published and setup time measured on two pilot setups.",
              ("Connector setup time", "min", 120, 60),
              [(datetime(2026, 11, 16, 9, 5), 110, "Checklist draft removed two manual steps.")])
    e5 = goal(emp, "Learn AI coding tools and set them up in my daily workflow", "Own Goals", 5, "active",
              "Three AI tools set up and used every week.",
              ("AI tools set up and used weekly", "", 0, 3),
              [(datetime(2026, 12, 8, 9, 15), 1, "Coding assistant set up."), (datetime(2026, 12, 15, 9, 10), 2, "Test-writing helper added.")])
    e6 = goal(emp, "Work on the HSC App connector settings feature", "Future Goals", 15, "active",
              "Settings-page stories delivered for the Q1 2027 release.",
              ("Settings-page stories done", "", 0, 8),
              [(datetime(2026, 12, 9, 9, 20), 2, "Page layout story done."), (datetime(2026, 12, 16, 9, 20), 3, "")])
    # Weights: Customer Success 40 · Company Goals 30 (15 + 15) · Own Goals 15 (10 + 5) · Future Goals 15 = 100.
    # The weekly habit: a few minutes each Monday, so the trail spans the quarter.
    link(e1, "CONN-101", "implementer", "Retries with back-off for timeouts.", datetime(2026, 11, 9, 9, 10), weightage=10, approval="approved")
    link(e1, "CONN-108", "owner", "Found and fixed the start-up failure.", datetime(2026, 11, 23, 9, 5), weightage=5, approval="approved")
    link(e1, "CONN-115", "implementer", "Kai Demo reviewed the tests.", datetime(2026, 12, 14, 9, 6))
    link(e2, "CONN-121", "owner", "", datetime(2026, 12, 14, 9, 8), weightage=5, approval="changes_requested",
         comment="Add a note on who used the guide and what it changed.")
    link(e4, "CONN-126", "owner", "Draft ready; pilot not run yet.", datetime(2026, 12, 18, 16, 30))
    link(e5, "CONN-182", "owner", "Setup notes shared with the team.", datetime(2026, 12, 8, 9, 14))
    link(e6, "CONN-180", "owner", "First HSC App story.", datetime(2026, 12, 9, 9, 18))
    link(e6, "CONN-181", "owner", "In progress: save and validate.", datetime(2026, 12, 16, 9, 22))
    # Work still in progress, so every goal type shows done (dark) and in-progress (light) Jira in the Home donut.
    for g, key, day in [(e1, "CONN-200", 18), (e1, "CONN-201", 17), (e1, "CONN-202", 16), (e1, "CONN-203", 15), (e1, "CONN-204", 18),
                        (e1, "CONN-205", 17), (e4, "CONN-206", 17), (e2, "CONN-207", 16), (e5, "CONN-208", 18), (e5, "CONN-209", 15),
                        (e6, "CONN-210", 18)]:
        link(g, key, "owner", "", datetime(2026, 12, day, 9, 30))

    # ---- Manager Demo: also an employee with their own goals (agreed with Rahul Demo), Jira work and evidence ----
    m1 = goal(mgr, "Resolve pilot-site customer escalations quickly", "Customer and operational impact", 30, "active",
              "Every pilot escalation has a fix plan within one working day.",
              ("Median escalation response time", "hours", 48, 12),
              [(datetime(2026, 11, 16, 8, 30), 36, ""), (datetime(2026, 12, 7, 8, 30), 24, "Escalation rota in place."),
               (datetime(2026, 12, 14, 8, 30), 20, "Two escalations closed in a day.")])
    m2 = goal(mgr, "Speed up code review across Dev and QA", "Process improvement", 25, "active",
              "Median review wait under one working day for both teams.",
              ("Median review wait", "hours", 30, 8),
              [(datetime(2026, 11, 30, 8, 40), 20, "Review checklist live."), (datetime(2026, 12, 14, 8, 40), 14, "")])
    m3 = goal(mgr, "Give the teams a sprint health view", "Process improvement", 15, "active",
              "Both teams review the dashboard at every retrospective.",
              ("Teams using the dashboard", "", 0, 2), [(datetime(2026, 12, 11, 15, 0), 1, "Dev team using it.")])
    m4 = goal(mgr, "Learn AI tools and set them up for the team", "Own Goals", 15, "active",
              "Three AI tools set up and documented for the team.",
              ("AI tools set up for the team", "", 0, 3),
              [(datetime(2026, 12, 1, 9, 0), 1, "AI code review on."), (datetime(2026, 12, 15, 9, 0), 2, "Course finished.")])
    m5 = goal(mgr, "Plan HSC App connector features for Q1 2027", "Future Goals", 15, "active",
              "Roadmap agreed with product and every item estimated.",
              ("Roadmap items estimated", "", 0, 10), [(datetime(2026, 12, 15, 16, 0), 4, "Discovery workshop held.")])
    # Weights: Customer Success 30 · Company Goals 40 (25 + 15) · Own Goals 15 · Future Goals 15 = 100.
    link(m1, "CONN-185", "owner", "Ran the escalation and confirmed the fix with the customer.", datetime(2026, 11, 23, 8, 45))
    link(m1, "CONN-186", "coordinator", "", datetime(2026, 12, 7, 8, 45))
    link(m2, "CONN-187", "owner", "", datetime(2026, 11, 30, 8, 45))
    link(m3, "CONN-188", "owner", "", datetime(2026, 12, 14, 8, 45))
    link(m4, "CONN-189", "owner", "Set up for both teams.", datetime(2026, 12, 1, 9, 5))
    link(m5, "CONN-191", "coordinator", "Ran the workshop with product.", datetime(2026, 12, 15, 16, 5))
    link(m5, "CONN-190", "owner", "Roadmap estimates in progress.", datetime(2026, 12, 15, 16, 6))
    for g, key, day in [(m1, "CONN-211", 18), (m1, "CONN-212", 17), (m1, "CONN-213", 18), (m1, "CONN-214", 16), (m2, "CONN-215", 17),
                        (m2, "CONN-216", 16), (m3, "CONN-217", 18), (m3, "CONN-218", 15), (m4, "CONN-219", 17), (m4, "CONN-220", 16),
                        (m5, "CONN-221", 18)]:
        link(g, key, "owner", "", datetime(2026, 12, day, 8, 50))

    # ---- Priya Demo: submitted 17 Dec; manager review in progress ----
    p1 = goal(priya, "Improve API error messages for integrators", "Customer and operational impact", 50, "active",
              "Top error messages rewritten; style guide published; integrator feedback collected.",
              ("Error messages rewritten", "", 0, 30),
              [(datetime(2026, 11, 30, 10, 0), 12, ""), (datetime(2026, 12, 14, 10, 0), 24, "Style guide published.")])
    p2 = goal(priya, "Automate release-note generation", "Process improvement", 50, "active",
              "Release notes generated from merged changes and published as a draft.",
              ("Release-note steps automated", "", 0, 5), [(datetime(2026, 12, 11, 16, 0), 4, "Demoed at the sprint review.")])
    link(p1, "CONN-140", "owner", "Rewrote 24 messages.")
    link(p1, "CONN-144", "owner")
    link(p2, "CONN-146", "owner")
    link(p2, "CONN-148", "implementer", "Paired with Kai Demo on publishing.")
    ap_p = appraisal(priya, "submitted", 2, "Clearer API errors for integrators and automated release notes.", datetime(2026, 12, 17, 15, 0))
    claim(ap_p, p1, "I rewrote 24 error messages in the public API.", ["jira:CONN-140"])
    claim(ap_p, p1, "I published the error-message style guide.", ["jira:CONN-144"])
    claim(ap_p, p1, "This cut related support tickets by 30%.", [])
    claim(ap_p, p2, "I built the step that collects merged changes for release notes.", ["jira:CONN-146"])
    claim(ap_p, p2, "With Kai Demo, I added publishing of draft release notes.", ["jira:CONN-148"])
    db.add(ManagerReview(appraisal_id=ap_p.id, manager_id=mgr.id, status="draft",
                         feedback="Strong delivery on error messages. Please share the ticket data behind the 30% figure."))

    # ---- Kai Demo: submitted 18 Dec, not reviewed yet ----
    k1 = goal(kai, "Add contract tests for the badge-sync connector", "Quality and reliability", 60, "active",
              "Contract tests cover the response schema and error responses.",
              ("Contract test coverage", "%", 20, 90), [(datetime(2026, 11, 20, 9, 0), 50, ""), (datetime(2026, 12, 16, 9, 0), 75, "")])
    k2 = goal(kai, "Stabilise the CI pipeline", "Technical development and engineering excellence", 40, "active",
              "Flaky auth test fixed; CI runs reuse the dependency cache.",
              ("Median CI run", "min", 25, 12), [(datetime(2026, 12, 10, 9, 0), 15, "Dependency cache reused.")])
    link(k1, "CONN-152", "owner")
    link(k1, "CONN-155", "owner", "Employee Demo reviewed the error-response cases.")
    link(k2, "CONN-130", "investigator", "Root cause: shared token cache between tests.")
    link(k2, "CONN-158", "implementer")
    ap_k = appraisal(kai, "submitted", 1, "Contract tests for badge-sync and a steadier CI pipeline.", datetime(2026, 12, 18, 10, 30))
    claim(ap_k, k1, "I added contract tests for the badge-sync response schema.", ["jira:CONN-152"])
    claim(ap_k, k1, "I covered badge-sync error responses with contract tests.", ["jira:CONN-155"])
    claim(ap_k, k2, "I found the cause of the flaky authentication test.", ["jira:CONN-130"])
    claim(ap_k, k2, "I made CI runs reuse the dependency cache.", ["jira:CONN-158"])

    # ---- Sam Demo: draft only ----
    s1 = goal(sam, "Reduce flaky integration tests", "Quality and reliability", 100, "active",
              "Flaky tests quarantined and the fixture race condition fixed.",
              ("Flaky integration tests", "", 18, 0), [(datetime(2026, 12, 15, 9, 0), 6, "Known flaky tests quarantined.")])
    link(s1, "CONN-160", "owner")
    link(s1, "CONN-162", "owner", "Fix in review.")
    # A goal Sam proposed that Manager Demo has not agreed yet (shows the agree step in Team reviews).
    goal(sam, "Learn AI test-generation tools", "Own Goals", 10, "draft",
         "Test suites generated with AI tools and reviewed by a person.", ("Test suites generated and reviewed", "", 0, 4))
    ap_s = appraisal(sam, "draft", 1, "Fewer flaky integration tests.")
    claim(ap_s, s1, "I moved known flaky tests into a quarantine suite.", ["jira:CONN-160"])

    # ---- Leo Demo: not started ----
    l1 = goal(leo, "Migrate connector configs to the new schema", "Delivery and project outcomes", 100, "at_risk",
              "All connector configs converted to schema v2.",
              ("Connector configs migrated", "", 0, 40), [(datetime(2026, 11, 25, 9, 0), 14, "Blocked on the schema review.")])
    link(l1, "CONN-150", "owner")
    link(l1, "CONN-165", "owner")

    handwritten = {emp.id: "none", priya.id: "submitted", kai.id: "submitted", sam.id: "draft", leo.id: "none"}
    # Appraisal stage for the other named people (a realistic mix, shown to HR as workflow status only).
    named_stage = {exe.id: "none", cto.id: "none", cco.id: "none", rahul.id: "none", mgr.id: "none",
                   nina.id: "submitted", omar.id: "acknowledged", lena.id: "reviewed", ravi.id: "draft",
                   tom.id: "submitted", aisha.id: "reviewed", ben.id: "none",
                   hr.id: "submitted", grace.id: "reviewed", ivan.id: "draft",
                   sofia.id: "reviewed", marco.id: "acknowledged", ella.id: "submitted", noah.id: "none"}
    heads = {"Leadership": exe, "Development": rahul, "CS/PS": nina, "IT": tom, "HR": hr, "Sales & Marketing": sofia}

    # ---- numbered filler so every department reaches its headcount ----
    stage: dict[int, str] = {**handwritten, **named_stage}
    for dept, (people, submitted, reviewed, acknowledged) in TEAM_TARGETS.items():
        slug = re.sub(r"[^a-z]+", "-", dept.lower()).strip("-")
        roles = FILLER_ROLES[dept]
        n = 1
        while len(members[dept]) < people:
            team, title = roles[(n - 1) % len(roles)]
            user(f"{slug}{n}.demo", f"{dept} Demo {n}", dept, heads[dept], title=title, team=team,
                 location=LOCATIONS[(n + len(dept)) % len(LOCATIONS)], start=date(2018 + (n * 3 + len(dept)) % 8, 1 + n % 12, 1 + (n * 5) % 27))
            n += 1
        # Fill the stage counts the department still needs from its numbered people.
        have = [stage[m.id] for m in members[dept] if m.id in stage]
        count = lambda lvl: sum(STAGES.index(s) >= STAGES.index(lvl) for s in have)  # noqa: E731
        need_ack = acknowledged - count("acknowledged")
        need_rev = reviewed - count("reviewed") - need_ack
        need_sub = submitted - count("submitted") - need_ack - need_rev
        filler = [m for m in members[dept] if m.id not in stage]
        plan = ["acknowledged"] * need_ack + ["reviewed"] * need_rev + ["submitted"] * need_sub
        assert min(need_ack, need_rev, need_sub) >= 0 and len(plan) <= len(filler), f"stage targets do not fit {dept}"
        for m, s in zip(filler, plan + ["none"] * (len(filler) - len(plan))):
            stage[m.id] = s

    # ---- appraisals and reviews for everyone without a hand-written story ----
    by_id = {u.id: u for dept in members.values() for u in dept}
    i = 0
    for uid, s in stage.items():
        if uid in handwritten or s == "none":
            continue
        u = by_id[uid]
        a = appraisal(u, "draft" if s == "draft" else "submitted", 1, f"Q4 progress on my {u.title.lower() if u.title else 'role'} goals.",
                      None if s == "draft" else datetime(2026, 12, 15 + i % 4, 9 + i % 6, 0))
        if s in ("reviewed", "acknowledged"):
            db.add(ManagerReview(appraisal_id=a.id, manager_id=u.manager_id, status="submitted",
                                 feedback="Good progress against the agreed goals; evidence is clear. Keep the weekly updates going.",
                                 submitted_at=datetime(2026, 12, 18, 12, 0),
                                 acknowledged_at=datetime(2026, 12, 20, 9, 0) if s == "acknowledged" else None))
        i += 1

    # ---- department goals for everyone without hand-written ones ----
    has_goals = set(handwritten) | {mgr.id, exe.id}  # Manager Demo has hand-written goals; goals are optional for Executive Demo
    weights = {2: [50, 50], 3: [40, 30, 30], 4: [40, 20, 20, 20]}
    k = 0
    for dept, people in members.items():
        templates = DEPT_GOALS[dept]
        for m in people:
            if m.id in has_goals:
                continue
            n = 2 + k % 3
            for j in range(n):
                cat, title, criteria, metric = templates[(k + j * 2) % len(templates)]
                status = "completed" if (k + j) % 5 == 0 else "at_risk" if (k + j) % 7 == 3 else "active"
                # Share of the way to the target, by status: done, behind, or somewhere in the middle.
                share = 1.0 if status == "completed" else 0.15 + 0.1 * (k % 3) if status == "at_risk" else 0.35 + 0.1 * ((k + j) % 6)
                _, _, start, target = metric
                precise = not (float(start).is_integer() and float(target).is_integer())
                at = lambda f: round(start + f * (target - start), 1 if precise else 0)  # noqa: E731
                history = [(datetime(2026, 11, 13, 10, 0), at(share / 2), "Check-in update."),
                           (datetime(2026, 12, 1 + (k + j) % 18, 9, 30), at(share), "")]
                g = goal(m, title, cat, weights[n][j], status, criteria, metric, history)
            k += 1

    # ---- Reminders between people (in-app). One of each direction so every demo role has something in its inbox. ----
    db.flush()
    for sender, recipient, topic, msg, at, read in [
        (hr, mgr, "review_appraisal", "Hi Manager, Priya's self-appraisal was submitted on 17 December and is waiting for your review. "
         "The window closes on 8 January. Thanks, HR", datetime(2026, 12, 18, 9, 30), False),
        (mgr, emp, "link_jira", "Hi Employee, please link the Jira issues you resolved this week to your goals before Friday's check-in. Thanks!",
         datetime(2026, 12, 19, 16, 5), False),
        (sam, mgr, "agree_goals", "Hi Manager, I proposed a new Own goal (Learn AI test-generation tools). Could you review and agree it? Thanks, Sam",
         datetime(2026, 12, 18, 11, 20), True),
        (hr, emp, "start_appraisal", "Hi Employee, the Q4 self-appraisal window is open until 8 January. You can start a draft any time. Thanks, HR",
         datetime(2026, 12, 17, 10, 0), True),
    ]:
        db.add(Reminder(sender_id=sender.id, recipient_id=recipient.id, topic=topic, message=msg, created_at=at, read_at=at if read else None))

    db.commit()
    db.close()
    print(f"Seeded synthetic demo data: 68 people in 6 departments, {len(fixture)} Jira issues in the mock project.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="drop and recreate all tables first")
    seed(parser.parse_args().reset)
