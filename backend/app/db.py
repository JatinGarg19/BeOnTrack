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
    if "linked_as_done" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE goal_jira_links ADD COLUMN linked_as_done BOOLEAN"))
    if "weightage" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE goal_jira_links ADD COLUMN weightage INTEGER"))
    if "auto_linked" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE goal_jira_links ADD COLUMN auto_linked BOOLEAN DEFAULT FALSE"))
    if "auto_reason" not in cols:
        with eng.begin() as conn:
            conn.execute(text("ALTER TABLE goal_jira_links ADD COLUMN auto_reason VARCHAR(300)"))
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
