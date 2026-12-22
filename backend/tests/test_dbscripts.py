"""PostgreSQL scripts (db/init/*.sql) and the mock Jira stored in the database."""
import os
import subprocess
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_sql_scripts_match_the_models_and_seed():
    # Fails when a model, seed.py, reorg.py or the Jira fixture changed without `python -m app.dbscripts generate`.
    # Runs in its own process: generation swaps the database and settings for a throwaway SQLite file.
    env = {**os.environ, "BEONTRACK_SKIP_DOTENV": "1"}
    r = subprocess.run([sys.executable, "-m", "app.dbscripts", "check"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_sample_data_has_the_demo_people_and_jira():
    import json
    root = os.path.dirname(BACKEND)
    users = open(os.path.join(root, "db", "init", "03_sample_users.sql"), encoding="utf-8").read()
    for u in ("anshul.demo", "amit.demo", "harpreet.demo", "prerna.demo", "kaval.demo"):  # every sign-in button
        assert f"'{u}'" in users
    fixture = json.load(open(os.path.join(BACKEND, "data", "mock_jira", "conn_issues.json"), encoding="utf-8"))["issues"]
    jira = open(os.path.join(root, "db", "init", "04_sample_jira.sql"), encoding="utf-8").read()
    assert jira.count("INSERT INTO mock_jira_issues") == len(fixture)
    assert "'CONN-133'" in jira  # the planted prompt-injection issue stays in the sample data for the security test


def test_mock_jira_reads_the_database_and_falls_back_to_the_file(client):
    from app.db import session
    from app.jira_adapter.mock_adapter import MockJiraAdapter
    from app.config import settings
    from app.models import MockJiraIssue

    adapter = MockJiraAdapter(settings().mock_jira_file)
    import json
    fixture = json.load(open(settings().mock_jira_file, encoding="utf-8"))["issues"]
    assert len(adapter._issues()) == len(fixture)  # table empty (tests): the JSON fixture

    db = session()
    issue = {"key": "CONN-999", "fields": {"summary": "Only in the database", "updated": "2026-12-20T10:00:00.000+0000"}}
    db.add(MockJiraIssue(issue_key="CONN-999", project_key="CONN", position=0, issue=issue))
    db.commit()
    db.close()
    assert [i["key"] for i in adapter._issues()] == ["CONN-999"]
