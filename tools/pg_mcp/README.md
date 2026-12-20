# beontrack-postgres MCP server

Lets Claude Code read the local BeOnTrack Postgres database and make guarded row changes. It only connects to the
`beontrack` database on localhost. The data is synthetic demo data; don't point it at real HR or customer data.

## One-time setup

1. Run the setup script yourself. psql asks for the Postgres superuser password:
   `powershell -ExecutionPolicy Bypass -File E:\BeOnTrack\scripts\setup_local_postgres.ps1`
   It creates the `beontrack` database on your existing server (port 5432), an app role `beontrack` (owner) and
   an MCP role `beontrack_mcp` (SELECT/INSERT/UPDATE/DELETE only, no DDL, read-only by default). It stops without
   changing anything if either role or the database already exists; `-AllowExisting` re-runs over an earlier
   setup and resets both passwords. New random passwords reach psql via environment variables, never as arguments,
   and are stored only in `.env`. The old `.env` is copied to `.env.bak-<timestamp>`, and the SQLite line is kept
   as a comment. No server configuration (postgresql.conf, pg_hba.conf, port, service, firewall) is changed.
2. Stop the backend, then load the demo data into Postgres: `backend\.venv\Scripts\python.exe -m app.seed --reset`
3. Open a new Claude Code session in `E:\BeOnTrack` and approve the `beontrack-postgres` server from `.mcp.json`.

## Tools

| Tool | What it does |
|---|---|
| `list_tables` | Tables with exact row counts and column names |
| `describe_table` | Columns, primary key, unique and foreign keys, indexes |
| `query` | One SELECT / WITH / TABLE / VALUES / EXPLAIN / SHOW; read-only transaction, 5 s timeout, up to 500 rows, long values shortened |
| `preview_write` | Runs one INSERT / UPDATE / DELETE, reports rows affected (and RETURNING rows), then rolls back |
| `commit_write` | Applies a previewed statement by token: 10-minute expiry, and refused if the row count changed |

Safeguards: UPDATE and DELETE need a WHERE clause, a write may change at most 1,000 rows, only one statement is
allowed per call, and dollar-quoting is refused. Each commit is appended to `backend/logs/pg_mcp_writes.jsonl`.
Keep Claude Code's permission prompt on for `commit_write` (don't "always allow" it): that prompt is your confirmation.
Writes made here skip the app's own audit log.

## Switch the app back to SQLite

In `.env`, put the `DATABASE_URL=sqlite:///…` line back (it's kept as a comment) and restart the backend.

Offline guard checks: `backend\.venv\Scripts\python.exe tools\pg_mcp\test_checks.py`
