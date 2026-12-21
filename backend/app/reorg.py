"""Moves all current data into backup tables and loads a small organisation. Jira (the mock CONN project) stays.

    python -m app.reorg             # dry run: shows what would happen
    python -m app.reorg --apply     # does it
    python -m app.reorg --apply --tag 20261221

What happens with --apply:
1. Every table is copied to a backup table named bak_<tag>_<table> (people, goals, Jira links, appraisals, reviews, reminders, audit
   log, learning data, profile requests, goal types, cycles and Jira snapshots). SQLite databases are also copied to a .db file.
2. The live tables are emptied, except the settings the app needs (goal types, the review cycle) and the Jira snapshots (CONN).
3. The small organisation is created:
     Anshul Demo   manager, top of the organisation chart, Jira account acc-manager
       Amit Demo       software engineer, Jira account acc-employee
       Harpreet Demo   QA engineer, Jira account acc-kai
     Prerna Demo   HR, outside the reporting line (no manager, not drawn on the chart), no Jira account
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

PEOPLE = [  # username, name, department, manager username, Jira account, title, team, flags
    ("anshul.demo", "Anshul Demo", "Development", None, "acc-manager", "Engineering Manager", "Dev", {}),
    ("amit.demo", "Amit Demo", "Development", "anshul.demo", "acc-employee", "Software Engineer", "Dev", {}),
    ("harpreet.demo", "Harpreet Demo", "Development", "anshul.demo", "acc-kai", "QA Engineer", "QA", {}),
    ("prerna.demo", "Prerna Demo", "HR", None, None, "Head of People", "HR", {"is_hr": True}),
]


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
        depts = {n: Department(name=n) for n in ("Development", "HR")}
        db.add_all(depts.values())
        db.flush()
        by_username: dict[str, User] = {}
        for username, name, dept, boss, jira, title, team, flags in PEOPLE:  # the manager is created first, so he is the chart's root
            u = User(username=username, name=name, department_id=depts[dept].id, manager_id=by_username[boss].id if boss else None,
                     jira_account_id=jira, title=title, team=team, location="Bengaluru", start_date=date(2022, 4, 4), **flags)
            db.add(u)
            db.flush()
            by_username[username] = u
        db.commit()
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="do it (without this, only shows the plan)")
    ap.add_argument("--tag", default=datetime.now().strftime("%Y%m%d"), help="backup table prefix suffix (default: today's date)")
    args = ap.parse_args()
    ensure_schema()
    print("Before:", counts())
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
