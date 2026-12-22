# BeOnTrack: notes for Claude

BeOnTrack is a hackathon prototype (Alert Enterprise AI Productivity Hackathon, 21–22 December 2026): Jira evidence → AI-drafted, cited self-appraisal → manager review → HR and executive oversight. **Read [docs/HANDBOOK.md](docs/HANDBOOK.md) first**: it lists every screen, feature, rule, decision, setting and run step.

## Rules that always apply
- **Synthetic data only.** Never connect company Jira, HR systems, customer data or production systems.
- **Secrets:** never in code, the repo, `.env` or chat. `ANTHROPIC_API_KEY` is a user environment variable that the user sets themselves (handbook section 13). Never ask for, print or type keys, tokens or passwords; the user types them in their own terminal.
- **The AI never rates, ranks, compares people, promotes or sets pay.** Keep the guards in `backend/app/ai/guards.py` and the output checks in each AI flow.
- **Commit or push only when the user asks.** Remote: https://github.com/hardysaini-spec/BeOnTrack (private), branch `main`.
- **API cost:** don't run live model calls or live evals (`-Provider claude`) unless the user asks; each call costs money. Don't suggest Ollama or model downloads.
- **Demo data lives in local Postgres** (`DATABASE_URL` in `.env`). Don't reset it (`python -m app.seed --reset`) or import org files into it without asking. Remove anything you create while testing; CONN-115 must stay linked and reopened for the demo.
- Org policy: defer legal, HR, security and compliance decisions to the right Alert Enterprise team; use they/them for people whose pronouns aren't known; give absolute dates.

## Commands
- Backend tests: `cd backend; .\.venv\Scripts\python.exe -m pytest -q` (SQLite, never touches the demo database; SQLite does not enforce foreign keys).
- Frontend checks: `cd frontend; npx tsc --noEmit; npm run build`.
- Dev servers: "backend" and "frontend" in `.claude/launch.json`. **The backend has no `--reload`: restart it after backend changes.**
- Offline evals: `.\scripts\run_evals.ps1`. Changing a prompt changes its version hash, so the replayed answers go stale and must be re-recorded (handbook section 12.4).
- Screenshots: `node scripts/mockups/shoot.mjs docs/screens` against a throwaway database (`backend/shots.db`, the "backend-shots" server), never the demo one; see handbook 12.6.

## Conventions
- Python 3.12, FastAPI, SQLAlchemy 2, Pydantic; React + TypeScript (Vite). All routes in `backend/app/api.py`.
- New columns on existing tables need an entry in `db.ensure_schema()` so the live Postgres database upgrades without a reset.
- PostgreSQL only; the app refuses SQLite (tests set `BEONTRACK_ALLOW_SQLITE=1`). `db/init/*.sql` (schema, master data, sample people, sample Jira) is generated: after changing a model, the demo snapshot (`backend/demo-data/beontrack-demo.db`) or the Jira fixture, run `python -m app.dbscripts generate` from `backend` (a test fails when the files are stale).
- Frontend CSS prefixes per area: `lg-` learning, `rm-` reminders, `ro-` reopened, `os-` org sync. The phone layout is the `@media (max-width: 760px)` block at the end of `styles.css`.
- Every AI flow: schema-validated JSON, citations checked against what was sent, a fixed-rule fallback or a clear 503, metadata-only tracing.
- Keep `docs/HANDBOOK.md`, `README.md`, `security/security_note.md` and `docs/AI_INVENTORY.md` up to date when features change, and re-take screenshots.
