import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_engine = None
_Session = None


def engine():
    global _engine, _Session
    if _engine is None:
        url = settings().database_url
        if not url:
            raise RuntimeError("DATABASE_URL is not set. BeOnTrack uses PostgreSQL: run it with Docker (docker compose up), or set "
                               "DATABASE_URL=postgresql+psycopg://beontrack:<password>@localhost:5432/beontrack in .env (see README).")
        # SQLite is kept only for the automated tests and SQL generation (app.dbscripts), which use a temporary file.
        if url.startswith("sqlite") and os.environ.get("BEONTRACK_ALLOW_SQLITE") != "1":
            raise RuntimeError("DATABASE_URL points at SQLite, which BeOnTrack no longer uses. Use PostgreSQL: run it with Docker "
                               "(docker compose up), or set DATABASE_URL=postgresql+psycopg://... in .env (see README).")
        kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
        _engine = create_engine(url, future=True, **kwargs)
        _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset_engine() -> None:
    global _engine, _Session
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _Session = None


def get_db():
    engine()
    db = _Session()
    try:
        yield db
    finally:
        db.close()


def session():
    engine()
    return _Session()


def ensure_schema() -> None:
    """Creates missing tables, then adds columns introduced after a database was first created, without dropping data.

    Base.metadata.create_all only creates whole tables, so an existing Postgres database needs this for new columns.
    """
    from sqlalchemy import inspect, text

    eng = engine()
    Base.metadata.create_all(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("goal_jira_links")}
    added = {"linked_as_done": "BOOLEAN", "work_summary": "TEXT", "work_summary_source": "VARCHAR(10)", "weightage": "INTEGER",
             "auto_linked": "BOOLEAN DEFAULT FALSE", "auto_reason": "VARCHAR(300)",
             "approval_status": "VARCHAR(20) DEFAULT 'pending'", "employee_weightage": "INTEGER", "manager_comment": "VARCHAR(500)",
             "approved_by": "INTEGER", "approved_at": "TIMESTAMP"}
    for name, sql_type in added.items():
        if name not in cols:
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE goal_jira_links ADD COLUMN {name} {sql_type}"))
    goal_cols = {c["name"] for c in inspect(eng).get_columns("goals")}
    for name, sql_type in {"awaiting": "VARCHAR(10) DEFAULT 'manager'", "recommended_weight": "INTEGER", "manager_reason": "VARCHAR(300)",
                                 "modified_from": "INTEGER", "modified_reason": "VARCHAR(300)", "modified_at": "TIMESTAMP", "modified_ack": "BOOLEAN DEFAULT FALSE",
                                 "delete_requested_by": "INTEGER", "delete_reason": "VARCHAR(300)", "delete_requested_at": "TIMESTAMP", "delete_response": "VARCHAR(300)",
                                 "change_title": "VARCHAR(200)", "change_criteria": "VARCHAR(500)", "change_weight": "INTEGER", "change_reason": "VARCHAR(300)",
                                 "change_requested_at": "TIMESTAMP", "change_response": "VARCHAR(300)"}.items():
        if name not in goal_cols:
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE goals ADD COLUMN {name} {sql_type}"))
    with eng.begin() as conn:  # goal types were renamed on 21 December 2026: Own Goals -> Personal Goals, Company Goals -> Organization Goals
        for old, new in (("Own Goals", "Personal Goals"), ("Company Goals", "Organization Goals")):
            conn.execute(text("UPDATE goals SET category = :new WHERE category = :old"), {"old": old, "new": new})
            conn.execute(text("UPDATE goal_types SET label = :new WHERE label = :old"), {"old": old, "new": new})
    for table, col, sql_type in (("users", "goal_role", "VARCHAR(40)"), ("goal_plan_items", "goal_id", "INTEGER"), ("goal_jira_links", "contribution_roles", "JSON"), ("goal_plans", "reviewed_sig", "VARCHAR(40)"), ("goal_plans", "proposed_sig", "VARCHAR(40)")):
        if col not in {c["name"] for c in inspect(eng).get_columns(table)}:
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {sql_type}"))
    with eng.begin() as conn:  # non-Jira contributions were removed from the product: drop their table and rows
        conn.execute(text("DROP TABLE IF EXISTS goal_evidence"))
    _backfill_linked_as_done()


def _backfill_linked_as_done() -> None:
    """Links made before the column existed: use the issue's resolved date on its stored snapshot (the best record available)."""
    from sqlalchemy import select

    from .models import GoalJiraLink, JiraIssueSnapshot

    db = session()
    try:
        rows = db.execute(select(GoalJiraLink, JiraIssueSnapshot).join(JiraIssueSnapshot, GoalJiraLink.snapshot_id == JiraIssueSnapshot.id)
                          .where(GoalJiraLink.linked_as_done.is_(None))).all()
        for link, snap in rows:
            link.linked_as_done = bool((snap.fields or {}).get("resolved"))
        db.commit()
    finally:
        db.close()
