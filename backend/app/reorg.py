"""Moves all current data into backup tables and loads a small organisation. Jira (the mock CONN project) stays.

    python -m app.reorg             # dry run: shows what would happen
    python -m app.reorg --apply     # does it
    python -m app.reorg --apply --tag 20261221
    python -m app.reorg --people    # only adds or updates the people below; keeps all other data (no backup needed)

What happens with --apply:
1. Every table is copied to a backup table named bak_<tag>_<table> (people, goals, Jira links, appraisals, reviews, reminders, audit
   log, learning data, profile requests, goal types, cycles and Jira snapshots). SQLite databases are also copied to a .db file.
2. The live tables are emptied, except the settings the app needs (goal types, the review cycle) and the Jira snapshots (CONN).
3. The small organisation is created (two charts, shown side by side on HR's Organisation screen):
     Jasvir Demo   Head of Engineering and Delivery (top of the main chart)
       Harsh Demo      Director of Engineering
         Manas Demo      Senior Engineering Manager
           Anshul Demo     Engineering Manager, Jira account acc-manager
             Amit Demo       Development Lead, Jira account acc-employee
             Harpreet Demo   Development Lead, Jira account acc-kai
           Rohit Demo      DevOps Manager -> Neeraj Demo, Kiran Demo
           Deepak Demo     Database Manager -> Meera Demo, Arjun Demo
         Pankaj Demo     QA Manager -> Shivangi Demo (QA - Level 1)
       Vikas Demo      Head of CS/PS
         Ritu Demo       CS/PS Manager -> Karan Demo, Pooja Demo
     Kaval Demo    Chief Financial Officer (CFO), executive role (Company view), top of the second chart
       Prerna Demo     Head of People (HR role), Jira account acc-hr-prerna (HR project: HR-1 to HR-12)
       Sanjay Demo     Head of Finance
       Ajay Demo       Head of Operations
   Anshul, Amit, Harpreet and Prerna have mock Jira accounts (Mehak Demo, added in the app, uses acc-hr-mehak).
   Goals, links, appraisals and reminders start empty; the mock Jira (CONN) still holds the issues these accounts worked on.
The backup tables stay in the database; to bring the old data back, copy them over the live tables (or use the .db copy).
"""
import argparse
import os
import shutil
from datetime import date, datetime

from sqlalchemy import inspect, text

from .db import Base, engine, ensure_schema, session
from .models import (AppraisalClaim, AuditLog, Department, Goal, GoalJiraLink, GoalProgress, JiraAutoLinkSkip, LearningCards, LearningPlan,
                     LearningPractice, LearningQuiz, ManagerReview, ProfileRequest, Reminder, SelfAppraisal, User)

# Cleared, children before parents. Not listed (kept): goal_types, review_cycles, jira_issue_snapshots.
CLEAR_ORDER = [Reminder, LearningCards, LearningPractice, LearningQuiz, LearningPlan, AuditLog, ProfileRequest, ManagerReview, AppraisalClaim,
               SelfAppraisal, JiraAutoLinkSkip, GoalJiraLink, GoalProgress, Goal]

PEOPLE = [  # username, name, department, manager username, Jira account, title, team, flags (managers before their reports)
    # Engineering and delivery: Jasvir is the top of the main chart
    ("jasvir.demo", "Jasvir Demo", "Leadership", None, None, "Head of Engineering and Delivery", "Leadership", {}),
    # Management: Kaval (executive role: Company view) heads a second chart, drawn separately on the same screen
    ("kaval.demo", "Kaval Demo", "Leadership", None, None, "Chief Financial Officer", "Leadership", {"is_executive": True}),
    ("harsh.demo", "Harsh Demo", "Development", "jasvir.demo", None, "Director of Engineering", "Dev", {}),
    ("manas.demo", "Manas Demo", "Development", "harsh.demo", None, "Senior Engineering Manager", "Dev", {}),
    ("anshul.demo", "Anshul Demo", "Development", "manas.demo", "acc-manager", "Engineering Manager", "Dev", {}),
    ("amit.demo", "Amit Demo", "Development", "anshul.demo", "acc-employee", "Development Lead", "Dev", {}),
    ("harpreet.demo", "Harpreet Demo", "Development", "anshul.demo", "acc-kai", "Development Lead", "Dev", {}),
    ("pankaj.demo", "Pankaj Demo", "QA", "harsh.demo", None, "QA Manager", "QA", {}),
    ("shivangi.demo", "Shivangi Demo", "QA", "pankaj.demo", None, "QA - Level 1", "QA", {}),
    ("rohit.demo", "Rohit Demo", "DevOps", "manas.demo", None, "DevOps Manager", "DevOps", {}),
    ("neeraj.demo", "Neeraj Demo", "DevOps", "rohit.demo", None, "DevOps Engineer", "DevOps", {}),
    ("kiran.demo", "Kiran Demo", "DevOps", "rohit.demo", None, "DevOps Engineer", "DevOps", {}),
    ("deepak.demo", "Deepak Demo", "Database", "manas.demo", None, "Database Manager", "DB", {}),
    ("meera.demo", "Meera Demo", "Database", "deepak.demo", None, "Database Administrator", "DB", {}),
    ("arjun.demo", "Arjun Demo", "Database", "deepak.demo", None, "Database Developer", "DB", {}),
    ("vikas.demo", "Vikas Demo", "CS/PS", "jasvir.demo", None, "Head of CS/PS", "CS/PS", {}),
    ("ritu.demo", "Ritu Demo", "CS/PS", "vikas.demo", None, "CS/PS Manager", "CS/PS", {}),
    ("karan.demo", "Karan Demo", "CS/PS", "ritu.demo", None, "Customer Success Engineer", "CS/PS", {}),
    ("pooja.demo", "Pooja Demo", "CS/PS", "ritu.demo", None, "Professional Services Consultant", "CS/PS", {}),
    ("prerna.demo", "Prerna Demo", "HR", "kaval.demo", "acc-hr-prerna", "Head of People", "HR", {"is_hr": True}),
    ("sanjay.demo", "Sanjay Demo", "Leadership", "kaval.demo", None, "Head of Finance", "Leadership", {}),
    ("ajay.demo", "Ajay Demo", "Leadership", "kaval.demo", None, "Head of Operations", "Leadership", {}),
]
DEPARTMENTS = ("Leadership", "Development", "QA", "DevOps", "Database", "CS/PS", "HR")


def backup(tag: str) -> list[str]:
    eng = engine()
    names = [t for t in Base.metadata.sorted_tables]
    existing = set(inspect(eng).get_table_names())
    made = []
    with eng.begin() as conn:
        for t in names:
            if t.name not in existing:
                continue
            target = f"bak_{tag}_{t.name}"
            if target in existing:
                raise SystemExit(f"{target} already exists: use another --tag, or drop the old backup first.")
            conn.execute(text(f'CREATE TABLE "{target}" AS SELECT * FROM "{t.name}"'))
            made.append(target)
    if eng.dialect.name == "sqlite" and eng.url.database and os.path.exists(eng.url.database):
        copy = f"{os.path.splitext(eng.url.database)[0]}.before-reorg-{tag}.db"
        shutil.copyfile(eng.url.database, copy)
        made.append(copy)
    return made


def counts() -> dict[str, int]:
    db = session()
    try:
        return {m.__tablename__: db.query(m).count() for m in [User, Department, Goal, GoalJiraLink, SelfAppraisal, Reminder, AuditLog]}
    finally:
        db.close()


def reorganise() -> None:
    db = session()
    try:
        for u in db.query(User).all():
            u.manager_id = None  # so users can be deleted in any order
        db.flush()
        for model in CLEAR_ORDER:
            db.query(model).delete()
        db.query(User).delete()
        db.query(Department).delete()
        db.flush()
        depts = {n: Department(name=n) for n in DEPARTMENTS}
        db.add_all(depts.values())
        db.flush()
        by_username: dict[str, User] = {}
        for username, name, dept, boss, jira, title, team, flags in PEOPLE:  # managers first; Jasvir is created first, so he is the main chart's root
            u = User(username=username, name=name, department_id=depts[dept].id, manager_id=by_username[boss].id if boss else None,
                     jira_account_id=jira, title=title, team=team, location="Bengaluru", start_date=date(2022, 4, 4), **flags)
            db.add(u)
            db.flush()
            by_username[username] = u
        db.commit()
    finally:
        db.close()


def sync_people() -> None:
    """Adds missing departments and people from PEOPLE and updates existing ones (name, department, manager, title, team, Jira
    account, role flags). Nothing else changes: goals, links, appraisals and everyone not in PEOPLE stay as they are."""
    from sqlalchemy import select

    db = session()
    try:
        depts = {d.name: d for d in db.scalars(select(Department))}
        for n in DEPARTMENTS:
            if n not in depts:
                depts[n] = Department(name=n)
                db.add(depts[n])
        db.flush()
        by_username = {u.username: u for u in db.scalars(select(User))}
        for username, name, dept, boss, jira, title, team, flags in PEOPLE:
            u = by_username.get(username)
            if u is None:
                u = User(username=username, location="Bengaluru", start_date=date(2022, 4, 4))
                db.add(u)
                by_username[username] = u
            u.name, u.department_id, u.title, u.team, u.jira_account_id = name, depts[dept].id, title, team, jira
            u.manager_id = by_username[boss].id if boss else None
            u.is_hr, u.is_executive = flags.get("is_hr", False), flags.get("is_executive", False)
            db.flush()
        db.commit()
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="do it (without this, only shows the plan)")
    ap.add_argument("--people", action="store_true", help="only add or update the people in PEOPLE; keep all other data")
    ap.add_argument("--tag", default=datetime.now().strftime("%Y%m%d"), help="backup table prefix suffix (default: today's date)")
    args = ap.parse_args()
    ensure_schema()
    print("Before:", counts())
    if args.people:
        sync_people()
        print("After: ", counts())
        return
    if not args.apply:
        print(f"Dry run. --apply would copy every table to bak_{args.tag}_<table>, empty the live data tables and create:")
        for p in PEOPLE:
            print(f"  {p[1]:15} {p[5]:20} {p[2]:12} reports to: {p[3] or '-'}   Jira: {p[4] or '-'}")
        return
    made = backup(args.tag)
    print(f"Backed up {len(made)} items, e.g. {made[0]} ... {made[-1]}")
    reorganise()
    print("After: ", counts())


if __name__ == "__main__":
    main()
