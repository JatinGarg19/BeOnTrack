# BeOnTrack — Performance & Appraisal Copilot

Hackathon starter for the Alert Enterprise AI Productivity Hackathon (21–22 December 2026). Design: *BeOnTrack Appraisal Blueprint v2.4*. Everything about the app, down to small details, is in [docs/HANDBOOK.md](docs/HANDBOOK.md).
Employees link the Jira work they finish each week to agreed goals; at review time the AI drafts a cited self-appraisal,
the manager reviews it, and HR sees workflow counts. People make every decision; the AI never rates anyone.

**Synthetic data only.** The Jira data comes from a mock adapter serving a fictional project, CONN. Never connect company Jira, HR systems or real people's data.

## Prerequisites
- Docker Desktop (with WSL 2 on Windows)
- For local development without Docker: Python 3.12 and Node.js (LTS)
- A Claude API key (`ANTHROPIC_API_KEY`) for the AI features, which use Claude by default. Without one, the rest of the app works, and `MODEL_PROVIDER=fake` gives offline stand-in answers.
- Optional: Ollama with `llama3.1:8b` pulled, for the local-model bonus

## Start (one command)
```bash
cp .env.example .env        # then set SESSION_SECRET and POSTGRES_PASSWORD
docker compose up --build
```
Open http://localhost:8080 and sign in as a demo user. On first start the Postgres container loads the schema, master data and sample data from `db/init/*.sql` (see [Database](#database-postgresql)).

**On Windows, double-click instead:**
- **`Start BeOnTrack.bat`:**
  - starts Docker Desktop if it isn't running;
  - on first run, creates `.env` with random secrets;
  - builds and starts the containers, then opens the browser.
- **`Stop BeOnTrack.bat`:** stops the containers. The database is kept in the `dbdata` volume.
- **`BeOnTrack.exe` (optional, with the app icon):**
  - **Build:** run `.\scripts\build_exe.ps1`. It uses the C# compiler that ships with Windows, so nothing is downloaded.
  - **What it does:** runs `Start BeOnTrack.bat`. A copy elsewhere, such as on the desktop, still finds the project folder it was built in.
  - **Git:** the `.exe` itself is not committed.
- **Updating to the latest code: double-click `Update BeOnTrack.bat`** (or run `.\scripts\update_and_build.ps1`). One run does the whole update, and stops at the first problem with a message:
  1. Puts your uncommitted changes aside.
  2. Merges `origin/main`, then puts your changes back.
  3. Installs new backend packages.
  4. Regenerates `db/init/*.sql`.
  5. Runs the tests.
  6. Rebuilds and restarts Docker.
  7. Builds `BeOnTrack.exe` and `dist\BeOnTrack.zip`.

  It never commits or pushes. Options: `-SkipTests`, `-NoPull` (rebuild only), `-NoZip`, `-ResetData` (wipe the Docker database and reload the demo data; asks first).
- **Sharing with someone else:**
  - **Build:** run `.\scripts\package.ps1`. It writes `dist\BeOnTrack.zip`, about 7 MB.
  - **What's in it:** the app, the launchers, `BeOnTrack.exe` and a "HOW TO START" note. It never includes `.env`.
  - **The recipient:** needs Docker Desktop. They unzip the file and double-click `BeOnTrack.exe`.

## Demo users (DEMO_MODE=true only, no passwords)
A new database gets the team's shared demo data from `db/init` (the 28-person organisation and its activity, generated from `backend/demo-data/beontrack-demo.db`). The sign-in users:

| User | Role | Sees |
|---|---|---|
| anshul.demo | Manager of Amit and Harpreet | Their goals, appraisals after submission, and the Jira issues they link (approve or re-rate) |
| amit.demo | Employee (Jira account acc-employee) | Own goals, evidence and appraisal |
| harpreet.demo | Employee (Jira account acc-kai) | Own goals, evidence and appraisal |
| prerna.demo | HR | Cycle workflow counts for every team, with a progress tree per team; organisation; profile requests |
| kaval.demo | Executive (Chief Financial Officer) | Company view; view-only organisation |

The automated tests (and `python -m app.seed --reset`) still create the larger original demo (employee.demo, manager.demo, hr.demo, executive.demo and about 60 others). The previous data of the local database is kept in `bak_<date>_<table>` tables.

## Configuration (`.env`)
| Variable | Purpose |
|---|---|
| `SESSION_SECRET` | Signs session cookies and MCP caller contexts (32+ random characters) |
| `DEMO_MODE` | `true` enables password-less demo sign-in; keep `false` elsewhere |
| `MODEL_PROVIDER` | `claude` (default), `ollama` (local model; this one setting switches it) or `fake` (offline stand-in, for development or a demo without a key) |
| `CLAUDE_MODEL`, `CLAUDE_EFFORT` | Default `claude-opus-5-5`, effort `medium` |
| `OLLAMA_URL`, `OLLAMA_MODEL` | Local model for the +5 bonus. `OLLAMA_MODEL` defaults to `llama3.1:8b`; pull it first with `ollama pull llama3.1:8b` |
| `DATABASE_URL` | PostgreSQL only, for example `postgresql+psycopg://beontrack:<password>@localhost:5432/beontrack`. Docker sets it for you. There is no SQLite fallback: the app refuses to start without Postgres |
| `JIRA_MODE` | `mock` (default) or `cloud` (post-hackathon stub) |
| `BEONTRACK_TODAY` | Fixed app clock for demos and evals (default 2026-12-21) |

The Claude key is never stored in the repo: set `ANTHROPIC_API_KEY` on your machine (or run `ant auth login` for local development) and Compose passes it through.

When `MODEL_PROVIDER=claude`, requests use server-side refusal fallback (`fallbacks="default"`): if Claude declines a request on safety grounds, the API retries it on a fallback model. Remove `betas` and `fallbacks` in `backend/app/ai/provider.py` to turn it off.

## Database (PostgreSQL)
BeOnTrack runs on PostgreSQL only. SQLite is used just by the automated tests, as a throwaway file.

**The scripts** in `db/init`, which Postgres runs in name order:

| File | What it holds |
|---|---|
| `01_schema.sql` | Every table (`CREATE TABLE IF NOT EXISTS`) |
| `02_master_data.sql` | Master data: the 4 goal types, the departments and the 7 review cycles (quarterly and annual) |
| `03_sample_users.sql` | Sample people: the 29 people of the demo organisation, with their managers |
| `04_sample_jira.sql` | Sample Jira: the 93 synthetic CONN and HR issues the mock Jira serves (`mock_jira_issues` table), plus stored issue snapshots |
| `05_sample_activity.sql` | Sample activity: goals, Jira links, the self-appraisal, reminders, profile requests and history |

All of it is synthetic.

**How the build uses them:**
- `docker-compose.yml` mounts `db/init` into the Postgres container at `/docker-entrypoint-initdb.d`.
- Postgres runs the files once, when the `dbdata` volume is first created, so a new install comes up with the demo data and nothing to run by hand.
- The backend no longer seeds data. At start-up it only adds missing tables and columns (`db.ensure_schema()`), so an existing database keeps its data.
- The files are also in the shareable zip.

**Load the sample data again in Docker** (this **deletes** the data in the Docker database):

```powershell
docker compose down -v
```
```powershell
docker compose up -d
```

**Changing the data or the schema:**
- Don't edit the `.sql` files by hand. They are generated from `app/models.py`, the team's demo snapshot `backend/demo-data/beontrack-demo.db` and `backend/data/mock_jira/conn_issues.json`.
- After changing any of those (for example after refreshing the snapshot), run `python -m app.dbscripts generate` from `backend`, and commit the new `.sql` files.
- A test (`tests/test_dbscripts.py`) fails if they are out of date. You can also check with `python -m app.dbscripts check`.

**Local Postgres without Docker:**
- Point `DATABASE_URL` at an empty database (`scripts\setup_local_postgres.ps1` creates one).
- Then run `python -m app.dbscripts load` from `backend`.
- `load` refuses a database that already has people in it, so demo data is never overwritten.

## Local development without Docker
Needs PostgreSQL (see above): set `DATABASE_URL` in `.env`, then:
```bash
cd backend
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
set SESSION_SECRET=...  &  set DEMO_MODE=true            # PowerShell: $env:SESSION_SECRET="..."
python -m app.dbscripts load                           # empty database only: schema, master data, sample data
uvicorn app.main:app --reload --port 8000
# in another terminal
cd frontend && npm install && npm run dev              # http://localhost:5173, proxies /api to :8000
```

## Learning guide and reminders
- **Learning guide** (every role). For each of the user's goals there are six AI tools, all built on RAG over a curated Markdown library in `backend/data/learning`:
  - **Plan:** 3–6 weekly steps.
  - **Study notes:** key points, a worked example and common mistakes.
  - **Flashcards:** marked "knew it" or "review again".
  - **Quiz:** marked by the app, not the AI.
  - **Practice:** a hands-on task with AI learning feedback. There's no score, and attempts that look like they contain passwords or keys are refused before they reach the AI.
  - **Weak areas:** missed sections from quizzes and flashcards, with suggested next steps.
  - **Plus Ask the guide**, for free questions.
- **How the RAG works:**
  - Library search (BM25) picks the sections sent to the AI.
  - When it finds fewer than 2, the AI first rewrites the question into search keywords (smarter search).
  - Citations are checked against the sections actually sent; anything else is labelled general knowledge.
  - Every answer has a **Sources** panel: sections found, how well each matched, which were cited, and any AI search terms.
- **Library content:** five generic starter documents written for the demo. Add approved team material, such as product rule guides, as new files.
- **Reminders:**
  - HR can remind anyone, a manager their reports, and an employee their own manager. One reminder per person and topic a day.
  - In-app only; email is designed in but off.
  - AI help: drafts the message from facts the app computes, suggests whom to remind, and summarises the inbox. Each has a fixed-rule fallback.

## Reopened Jira issues
- **When it appears:** a Jira issue was linked to a goal while it was done, and Jira now shows it unresolved again. The employee and their manager both see a "Reopened in Jira" notice at the top of Home.
- **How it's detected:** each link records whether its issue was done when linked, and Home checks the issue's current state with the goal owner's Jira access.
- **Who can unlink:** the employee, or the manager, but the manager only while the issue is reopened. The notice is worked out from the live link, so it disappears for both once either of them unlinks, or once Jira shows the issue resolved again.
- **In the demo:** CONN-115 (Employee Demo, Customer Success) is reopened.

## Organisation import and export (HR only)
- **Where:** HR → Organisation → **Export CSV** / **Import CSV**.
- **What it's for:** keeping managers and basic details in sync with the HR system.
- **Matching key:** `employee_id`, the BeOnTrack user name.
- **Preview:** shows every change (manager moves, other updates, new, returning and leaving people) and blocks the import on any error: unknown managers or departments, reporting loops, duplicate IDs, protected accounts, bad dates.
- **Apply:** applies everything in one go, only for the exact file that was previewed, and audit-logs each change.
- **People not in the file** stay as they are.
- **Sample files and the column reference:** [docs/samples/org](docs/samples/org/README.md).

## Self-appraisal agent
**✦ Draft with AI** runs a small agent: it plans, calls read-only tools over the employee's own records (`get_my_goals`, `get_goal_evidence`, `get_my_appraisal`), reads each result, recovers from tool errors, and saves a draft only (the employee submits). It falls back to a single-call draft if it cannot finish; `APPRAISAL_AGENT=false` turns it off. Code: `backend/app/ai/appraisal_agent.py`.

## HR documents search (HR only)
- **Where:** HR → HR documents, search bar at the top.
- **✦ Search (AI):** answers from the HR documents only (RAG). Sections are found in code (BM25, with common word variants such as weightage → weights); the AI answers from them, every part cites its sections, and a **Sources** list under the answer opens each section. **Search by meaning:** the HR search skill `backend/data/skills/hr-doc-search/SKILL.md` lists words that mean the same thing (for example "how much a goal counts" → weight, priority); edit it to teach the search your team's language, no restart needed. When a search still finds little, the AI reads the skill and suggests extra keywords. It says when the documents don't cover a question, and declines to rate, rank, promote or pay anyone. If the AI is unavailable it shows the matching sections. Code: `backend/app/hr_library.py`, `backend/app/ai/hr_docs.py`; tests: `backend/tests/test_hr_docs.py`.

## Open it by hostname (other computers on the network)
- **Address:** the development frontend listens on all network interfaces, so it opens at `http://<computer-name>:5173` and at `http://<ip-address>:5173`, as well as at localhost.
  - It answers only to this computer's name, its company-domain form (`<name>.<USERDNSDOMAIN>`), localhost and IP addresses.
  - Add other names (for example a DNS alias) with `BEONTRACK_ALLOWED_HOSTS=name1,name2` before `npm run dev`.
- **Backend stays private:** it listens on `127.0.0.1:8000` only and is reached through the frontend's `/api` proxy, so the API is never exposed directly.
- **Other computers need a firewall rule.** Windows Firewall blocks inbound connections by default; on the same computer it works without one. An administrator can allow the port on the company and private networks only:
  `New-NetFirewallRule -DisplayName "BeOnTrack dev 5173" -Direction Inbound -Protocol TCP -LocalPort 5173 -Action Allow -Profile Domain,Private`
  Company-managed computers may block this by policy; ask IT.
- **Security:** with `DEMO_MODE=true`, anyone who can reach the address can sign in as a demo user without a password. That is acceptable only for synthetic demo data on a trusted network. Turn the firewall rule off after the demo.
- **Docker:** `docker compose up` already publishes the app on port 8080 on all interfaces.

## Tests and evals
```powershell
.\scripts\run_evals.ps1               # pytest (API, security and access tests + eval harness), then every case offline - free
```
- **75 golden cases** are in `evals/golden_cases.json`, and [evals/CASES.md](evals/CASES.md) lists them. 60 are automated: 40 run on the model, through the same functions the API uses, and 20 are code, security and access-control cases (AP-21, small-team suppression, became manual on 21 December 2026 when every team's counts were shown). The model cases cover the self-appraisal, coach, learning guide and reminders.
- **Grading:** programmatic checks (`evals/checks.py`) plus a predefined 0–2 rubric with six dimensions (`evals/rubric.json`).
- **Latest report:** [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md) (replay run v4, 21 December 2026). 41/41 model cases passed both the checks and the rubric in that run, and 21/21 code cases pass. Since then AP-12 (non-Jira evidence) was removed and AP-36, AP-37 and AP-42 were rebuilt on Jira evidence, so those answers need re-recording. The Learning guide tools added on 21 December 2026 (study notes, flashcards, practice feedback, next steps, AI search keywords) have unit tests but no golden cases yet.
- **How the report was run at no extra cost:** model answers were recorded in a Claude Code session and replayed through the app with `python evals/run_evals.py --provider replay`. No model is called, so anyone can rerun it after a code change. Details are in [evals/README.md](evals/README.md).
- **Live model runs:** `.\scripts\run_evals.ps1 -Provider claude` or `-Provider ollama`. These cost money or need a model download, and the team has chosen not to use them for the hackathon.
- **Tracing:** every model call is logged as metadata only to `backend/logs/ai_calls.jsonl`. Eval runs keep full traces per case in `evals/results/`.

## Security
[security/security_note.md](security/security_note.md) covers:
- the five entry points, their controls and tests;
- the planted injection test (CONN-133: PASS);
- 7 injection evals.

[docs/AI_INVENTORY.md](docs/AI_INVENTORY.md) is the AI inventory card.

## Local Postgres (optional, instead of Docker)
`scripts\setup_local_postgres.ps1` creates a separate `beontrack` database and two roles on a local Postgres server:
- `beontrack`: the app;
- `beontrack_mcp`: read by default, with guarded writes for the Postgres MCP server in `tools/pg_mcp`.

Run it yourself and type the passwords when it prompts; it writes `DATABASE_URL` to `.env`. Then load the scripts with `python -m app.dbscripts load` (from `backend`). Tests always use a throwaway SQLite file.

## MCP server and Skill
```bash
cd backend
set BEONTRACK_CONTEXT=<output of: python -m app.mcp_context employee.demo>
python -m app.mcp_server               # stdio MCP server with read tools and a draft-only tool
```
No tool takes a user ID; the caller comes from the signed context. The Skill is in `skills/beontrack-appraisal/SKILL.md`. The app also reads two run-time skills: `backend/data/skills/goal-linking/SKILL.md` (Jira auto-linking) and `backend/data/skills/hr-doc-search/SKILL.md` (HR documents search).

## Layout
```
backend/app/        FastAPI app: api.py, services.py, security.py, models.py, db.py, dbscripts.py, seed.py, reorg.py, mcp_server.py, profile.py, progress.py, goal_types.py
db/init/            PostgreSQL scripts: schema, master data, sample people, sample Jira (generated; run by Docker on first start)
backend/app/ai/     provider adapter (claude | ollama | fake), self-appraisal agent, coach, guards, tracing
backend/app/jira_adapter/   interface, mock adapter, cloud stub, mapping to allowlisted snapshots
backend/data/mock_jira/     synthetic CONN issues (Jira REST v3 field names)
backend/tests/      API, security, access-control and offline eval-harness tests
evals/              golden cases, checks, rubric, runner, replayed answers, results, reports
skills/             beontrack-appraisal/SKILL.md
tools/pg_mcp/       least-privilege Postgres MCP server (developer tooling)
scripts/            run_evals.ps1, setup_local_postgres.ps1
security/           security_note.md
docs/               AI_INVENTORY.md, EVAL_REPORT.md, PRODUCTIVITY.md
frontend/           React + TypeScript (Vite)
.github/workflows/  evals.yml (pytest on every push; live eval only with a repository secret)
```

## Troubleshooting
- `SESSION_SECRET must be set`: copy `.env.example` to `.env` and fill it in.
- Demo sign-in returns 404: `DEMO_MODE` is not `true`.
- Drafting returns 503: the model provider is unavailable, for example `ANTHROPIC_API_KEY` is not set. Linking Jira work and adding evidence still work; set the key, or switch to `MODEL_PROVIDER=fake` to keep developing.
- `python` opens the Microsoft Store on Windows: turn off the python.exe aliases under Settings → Apps → Advanced app settings → App execution aliases.
