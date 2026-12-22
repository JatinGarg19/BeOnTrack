# Shared demo database (snapshot)

`beontrack-demo.db` is a SQLite copy of the team's demo data, taken on 22 December 2026, so everyone can run the same demo.
**Synthetic data only**: fictional people, goals and Jira issues; no keys, passwords or email addresses.

## What is in it
- **The organisation:** 28 people in two charts. Jasvir Demo (Head of Engineering and Delivery) → Harsh → Manas → Anshul → Amit
  and Harpreet, with QA, DevOps, Database and CS/PS teams. Kaval Demo (Chief Financial Officer) → Prerna (HR), Sanjay and Ajay.
  It includes the people added in the app (Rohan, Aakash, Jatin, Mehak, Sandeep) and later changes, such as Kiran (SE3) and
  Deepak (Architect).
- **Sign-in users:** Amit, Harpreet, Anshul, Prerna (HR) and Kaval (executive), all ending in `.demo`.
- **Activity so far:** 1 goal, 23 Jira links, 1 self-appraisal, reminders, profile requests and the audit history.
- Mock Jira data (CONN and HR projects) is not in the database; it comes from `backend/data/mock_jira/conn_issues.json`.

## Use it
The app runs on PostgreSQL only (22 December 2026), so this file is no longer opened directly. It is the **source** of the
database scripts in `db/init` (`python -m app.dbscripts generate`), and those scripts load it into Postgres:

- **Docker:** a new database gets this data automatically on first start (`docker compose up --build`). To reload it,
  `docker compose down -v` (deletes the Docker database) and start again.
- **Local Postgres:** into an empty database, run `python -m app.dbscripts load` from `backend`.

New columns are added on the way (`db.ensure_schema()`), so the snapshot keeps working after code updates.

## Refresh the snapshot
Take a consistent copy while the backend runs, then drop the reorganisation backup tables (`bak_*`):

```powershell
backend\.venv\Scripts\python.exe -c "import sqlite3; s=sqlite3.connect('backend/beontrack.db'); d=sqlite3.connect('backend/demo-data/beontrack-demo.db'); s.backup(d); [d.execute(f'drop table \"{t}\"') for (t,) in d.execute(\"select name from sqlite_master where type='table' and name like 'bak!_%' escape '!'\").fetchall()]; d.commit(); d.execute('vacuum')"
```

Check it holds no secrets, then run `python -m app.dbscripts generate` (from `backend`) and commit the snapshot and `db/init/*.sql` together.
