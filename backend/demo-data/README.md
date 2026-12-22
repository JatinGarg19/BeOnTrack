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
From the repository root, with the backend stopped:

```powershell
Copy-Item backend\demo-data\beontrack-demo.db backend\beontrack.db
```

Then make sure `.env` has `DATABASE_URL=sqlite:///E:/BeOnTrack/backend/beontrack.db` (use your own path), and start the backend.
New columns are added automatically on start (`db.ensure_schema()`), so the snapshot keeps working after code updates.

Your own `backend/beontrack.db` is never committed (`*.db` is git-ignored); copy over it only if you want the shared data.

## Refresh the snapshot
Take a consistent copy while the backend runs, then drop the reorganisation backup tables (`bak_*`):

```powershell
backend\.venv\Scripts\python.exe -c "import sqlite3; s=sqlite3.connect('backend/beontrack.db'); d=sqlite3.connect('backend/demo-data/beontrack-demo.db'); s.backup(d); [d.execute(f'drop table \"{t}\"') for (t,) in d.execute(\"select name from sqlite_master where type='table' and name like 'bak!_%' escape '!'\").fetchall()]; d.commit(); d.execute('vacuum')"
```

Check it holds no secrets before committing.
