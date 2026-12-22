import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AI_TRACE", "off")  # tests do not write the AI call log


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BEONTRACK_SKIP_DOTENV", "1")  # tests never read a developer's .env
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("SESSION_SECRET", "test-secret-" + "x" * 40)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("MODEL_PROVIDER", "fake")
    monkeypatch.setenv("JIRA_MODE", "mock")
    monkeypatch.setenv("AUTO_LINK", "false")  # tests of manual linking; the auto-link tests switch it on
    monkeypatch.setenv("BEONTRACK_TODAY", "2026-12-21")
    from app import config, db
    config.reset_settings()
    db.reset_engine()
    from app import services
    services._AUTO_TRIED.clear()
    services._TYPE_GUESS.clear()
    from app.seed import seed
    seed(reset=True)
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c
    db.reset_engine()
    config.reset_settings()


def login(client, username):
    r = client.post("/api/auth/demo-login", json={"username": username})
    assert r.status_code == 200, r.text
    client.headers["x-csrf-token"] = r.json()["csrf"]
    return client


def make_room(client, by=30, employee="Employee Demo"):
    """The seeded demo people have goals adding up to 100; the limit is 80. The manager lowers the biggest goal so a new one fits.
    Leaves the manager signed in."""
    login(client, "manager.demo")
    emp = next(r for r in client.get("/api/manager/reviewees").json() if r["name"] == employee)
    goal = max(client.get(f"/api/manager/reports/{emp['user_id']}/goals").json()["goals"], key=lambda g: g["weight"])
    r = client.put(f"/api/goals/{goal['id']}/weightage", json={"weight": goal["weight"] - by, "reason": "Make room under the limit"})
    assert r.status_code == 200, r.text


def decide_everything(username: str = "employee.demo") -> None:
    """Test helper: the manager has agreed every goal and approved every Jira link of this person (so they can submit a self-appraisal)."""
    from app.db import session
    from app.goal_types import NOT_AGREED
    from app.models import Goal, GoalJiraLink, User
    with session() as db:
        uid = db.query(User).filter_by(username=username).one().id
        goals = db.query(Goal).filter(Goal.owner_id == uid, Goal.status != "closed").all()
        for g in goals:
            if g.status in NOT_AGREED:
                g.status = "active"
        db.flush()
        for l in db.query(GoalJiraLink).filter(GoalJiraLink.goal_id.in_([g.id for g in goals])).all():
            l.approval_status = "approved"
        db.commit()
