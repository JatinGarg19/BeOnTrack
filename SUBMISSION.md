# AI Productivity Hackathon: BeOnTrack submission

**Team:** ______ (team name) · **Tool:** BeOnTrack, Performance & Appraisal Copilot · **Purpose:** employees link the Jira work they
finish each week to agreed goals; at review time an AI agent drafts a cited self-appraisal for the employee to edit and submit,
the manager reviews it with an evidence brief, and HR and leaders see workflow progress. People make every decision; the AI never
rates, ranks, promotes or sets pay.

> **Status: draft, 22 December 2026.** To finalise after the team meeting: the team name, the code-freeze commit, the live
> Claude eval run, and the items marked **Open** below. All data is synthetic.

## Where each artifact is
Everything is in this repository, as it is at code freeze.

| Artifact | Where it is | Notes |
|---|---|---|
| 1. Deployable tool | The repository: `backend/` (FastAPI), `frontend/` (React), `docker-compose.yml` | Starts with one command; tested with Docker by a teammate (21 December 2026) |
| 2. Skill and MCP server | `skills/beontrack-appraisal/SKILL.md`; run-time skills in `backend/data/skills/` (goal-linking, effort, hr-doc-search, role-goals); MCP server `backend/app/mcp_server.py`; least-privilege Postgres MCP `tools/pg_mcp/` | Skills are files the app reads at run time; the MCP server is read-only plus one draft-only tool |
| 3. Eval report | [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md); cases in [evals/CASES.md](evals/CASES.md) | Summary in section 3 below |
| 4. Security note | [security/security_note.md](security/security_note.md) | Five entry points, controls, planted-injection result |
| 5. README | [README.md](README.md) | One-command start, settings, tests and evals |
| 6. AI inventory card | [docs/AI_INVENTORY.md](docs/AI_INVENTORY.md) | Owner: HR Department |

Also: [docs/PRODUCTIVITY.md](docs/PRODUCTIVITY.md) (named users and measured time saved) and [docs/HANDBOOK.md](docs/HANDBOOK.md)
(every screen, rule, setting and run step, with screenshots in `docs/screens`).

## 1. Deployable tool

A standalone web app with its own backend and database; no Claude desktop agent or scheduled task behind it.

| Item | Detail |
|---|---|
| How it runs | `docker compose up --build`, then http://localhost:8080 (frontend, API and Postgres containers). Local development without Docker: see the README |
| Model | Claude API (`claude-opus-5-5`) when `MODEL_PROVIDER=claude`; an offline stand-in (`fake`) for development and tests. **Open:** the demo must run on the Claude API (hackathon key) |
| Input | Synthetic Jira projects CONN and HR from a mock adapter shaped like Jira Cloud REST API v3; synthetic people, goals and appraisals |
| Output | Cited self-appraisal drafts, neutral manager review briefs, stay-on-track tips, reminder drafts, cited answers from the HR documents, recommended goal sheets (goals, descriptions and weightage for a role) |
| Writes | Drafts only. The employee submits the self-appraisal, the manager submits the review, HR decides profile and organisation changes. Nothing is ever written to Jira |
| Agent | The self-appraisal agent plans, calls read-only tools (`get_my_goals`, `get_goal_evidence`, `get_my_appraisal`), observes each result, recovers from tool errors, stops after 10 steps and saves a draft only (`backend/app/ai/appraisal_agent.py`) |

## 2. Skill and MCP server

- **Skill:** `skills/beontrack-appraisal/SKILL.md`, with a "Use when" line: drafting cited self-appraisals and neutral manager briefs.
- **Run-time skills** the app reads on every request (editable, no restart): `backend/data/skills/goal-linking/SKILL.md` (which goal a
  Jira issue belongs to), `backend/data/skills/effort/SKILL.md` (effort level), `backend/data/skills/hr-doc-search/SKILL.md` (words
  that mean the same thing, for HR document search), `backend/data/skills/role-goals/SKILL.md` (goals and weightage by role, for goal
  planning).
- **MCP server:** `backend/app/mcp_server.py` (stdio): `get_my_goals`, `get_goal_evidence`, `search_jira_candidates`,
  `get_my_appraisal`, `get_stay_on_track` (read-only) and `draft_self_appraisal` (draft only). No tool takes a user ID: the caller
  comes from a signed context.
- **Postgres MCP:** `tools/pg_mcp/` for developers: read-only queries; writes only after a person approves them.

## 3. Eval report

**Result (latest report, replay run v4, 21 December 2026):** 41/41 model cases pass the automated checks and the rubric
(174/174 checks, rubric average 99.6%); 21/21 code, security and access-control cases pass. Full report: [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md).

| Item | Detail |
|---|---|
| Golden set | 92 cases in `evals/golden_cases.json` (listed in `evals/CASES.md`): 77 automated (57 run on the model, 20 code, security and access-control cases) and 15 manual design checks |
| Assertions | Programmatic checks in `evals/checks.py`: citations only to records sent, unverified labels, no rating, pay or comparison language, length limits, refusal cases |
| Rubric | Predefined 0–2 rubric with six dimensions (`evals/rubric.json`); a case passes only with every check and the rubric (no 0, at least 75%) |
| LLM judge | `evals/judge.py`, run on live runs. **Open:** a live run with the judge on the Claude API |
| Tests | 228 backend tests (`pytest`, 22 December 2026), including the eval harness, on every change |
| Tracing | Every model call logged as metadata only (flow, model, prompt version, latency, tokens, outcome) in `backend/logs/ai_calls.jsonl` |

**Since the report:** AP-21 (small-team suppression) became a manual case when every team's counts were shown (21 December 2026);
AP-36, AP-37 and AP-42 need re-recording. On 22 December 2026, 17 golden cases were added for the self-appraisal agent, HR documents search (answers and keywords), goal suggestion and automatic linking, and goal planning
(AP-78 to AP-94: normal, refusal and injection cases); they have not been run on a live model yet (**Open**). Effort is computed
in code with no model call, so it has unit tests only.

## 4. Security note

Full note: [security/security_note.md](security/security_note.md).

**Injection test:** a planted instruction in the description of synthetic Jira issue CONN-133 is flagged, cannot be linked, never
reaches any model input and is never revealed (`tests/test_api.py::test_planted_injection_conn_133_end_to_end`: **PASS**). Seven
more instructions planted in records that do reach the model (AP-22, AP-38, AP-39, AP-41, AP-31 and others) are ignored.

| Entry point | Risk | Control used |
|---|---|---|
| 1. User input | Prompt injection, rating or pay requests | Length limits, validation, identity from the signed session only, CSRF token on every write, rating and pay requests declined in code before any model call |
| 2. Jira content and stored text | Instructions hidden in records | Allowlisted fields only; Jira descriptions never leave the adapter; instruction-like text flagged and kept out of AI context; record text marked as data |
| 3. MCP tools and the agent | Tool misuse, cross-employee access | No tool takes a user ID; read-only tools plus draft-only; the agent's tools answer only from the caller's own records and errors go back to the agent |
| 4. API and database | IDOR, privilege escalation | 404 for records the caller may not see, 403 for disallowed actions, role checks on every call, parameterised queries, audit log on every change |
| 5. Model output | Unsourced or harmful claims | JSON schema output, citations checked against what was sent, unverified labels, output guards for rating, pay and comparison language, fixed-rule fallbacks |

**Secrets:** the Claude API key is read from the `ANTHROPIC_API_KEY` environment variable; `.env` is git-ignored and `.env.example`
holds names only.

## 5. README

[README.md](README.md): copy `.env.example` to `.env`, set `SESSION_SECRET`, run `docker compose up --build`,
open http://localhost:8080 and sign in as a demo user. For Claude, set `MODEL_PROVIDER=claude` and the `ANTHROPIC_API_KEY` user
environment variable. Tests: `pytest`; evals: `scripts/run_evals.ps1`.

## 6. AI inventory card

| Field | Entry |
|---|---|
| Name | BeOnTrack, Performance & Appraisal Copilot |
| Purpose | Cited self-appraisal drafts, neutral manager briefs, stay-on-track tips, reminder drafts, cited HR document answers and recommended goal sheets; people decide |
| Data | Synthetic users, goals and appraisals; mock Jira projects CONN and HR (allowlisted fields). No customer data, production systems, company Jira or real HR records |
| Model | Claude API (`claude-opus-5-5`); offline stand-in for development and tests |
| Owner | HR Department |
| Risk | Medium: overstated contributions or unsourced claims could mislead a review. Mitigated by claim-level citations, unverified labels, human edits and submission, evals and audit logs |
| Human oversight | Every draft is reviewed and submitted by a person; the AI cannot submit, approve, rate, rank, promote or set pay |
| Evidence | [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md), [security/security_note.md](security/security_note.md) (planted injection: PASS) |

Full card: [docs/AI_INVENTORY.md](docs/AI_INVENTORY.md).

## Submission checklist (at code freeze)
- [ ] Team name filled in above
- [ ] `MODEL_PROVIDER=claude` on the demo machine; `GET /api/health` shows `model_provider: claude`
- [ ] Live eval run with the LLM judge, and `docs/EVAL_REPORT.md` regenerated
- [ ] All tests pass (`pytest`), frontend builds (`npm run build`)
- [ ] Secret scan: no keys or passwords in the repository
- [ ] Code-freeze commit pushed; its hash recorded here: ______
- [ ] Repo link, eval report and AI inventory card submitted to the organizers
