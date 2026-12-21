# AI inventory card — BeOnTrack

| Field | Entry |
|---|---|
| Purpose | Write 1-2 line descriptions of each linked Jira issue for the employee to edit; draft evidence-backed self-appraisals and neutral manager briefs from goals, Jira snapshots and employee notes; give up to three stay-on-track tips per employee from their own goals and evidence counts (no Jira text); guide employees' own learning goals with plans, study notes, flashcards, quizzes, practice tasks with learning feedback, weak-area next steps and answers from a curated learning library (cited; the AI may rewrite a question into search keywords when the library search finds too little); draft reminders between colleagues, suggest whom to remind and summarise a reminder inbox |
| Users | Employees, managers, HR, senior management (role-scoped) |
| Data used | Synthetic users, goals, appraisals; mock Jira project CONN (allowlisted fields); employee-provided evidence; curated learning library (generic starter material written for the demo; approved team material to be added) |
| Data excluded | Customer data, production systems, company Jira, real HR records, secrets |
| Model / provider | Claude API (`claude-opus-5-5`, effort `medium`, refusal fallback on) or a local model via Ollama, set by `MODEL_PROVIDER`. For the hackathon, the team chose no API billing and no model downloads: the eval answers come from a Claude Code session, and the demo build uses the offline stand-in (`MODEL_PROVIDER=fake`) unless the organizers provide a model. |
| Tools | MCP read tools and one draft-only tool; no tool can submit, approve, rate or change Jira |
| Human control | Employees edit and submit; managers review; the AI never rates, ranks, promotes or sets pay |
| Monitoring | Every model call is logged as metadata only (flow, model, prompt version, latency, tokens, outcome) in `backend/logs/ai_calls.jsonl`; prompts and outputs are not logged |
| Key risks | Overstated contribution, unsourced claims, prompt injection through Jira text, cross-employee access; learning answers presented as authoritative when they are general knowledge; pressuring or inaccurate reminders |
| Controls | Rating and pay requests declined in code before any model call; claim-level citations, unverified labels, flagged-text exclusion, role checks, audit log, evals on every change; coach tips validated (own goals only, no rating, ranking, pay or comparison language) with a fixed-rule fallback; reminders come from fixed rules, never the model; learning citations checked against the passages sent, uncited content labelled general knowledge, quizzes marked in code; practice feedback has no score, and attempts that look like passwords or keys are refused before any model call; reminder facts computed in code from records the sender may see, drafts limited to 70 words with no rating, pay, threat or new numbers, role-scoped recipients and a daily limit |
| Evals | 76 golden cases in `evals/golden_cases.json` (62 automated: 41 run on the model, 21 are code, security and access-control cases). Latest report: `docs/EVAL_REPORT.md` (replay run v4, 21 December 2026): 41/41 model cases pass the automated checks and the rubric; 21/21 code cases pass. Model answers were recorded in a Claude Code session (claude-opus-5-5) and replayed through the app's real code, with no API billing. The offline harness reruns on every `pytest` run. Not yet covered by golden cases: the Learning guide tools added 21 December 2026 (unit tests only). |
| Owner | ______ (to be named by the team) |
| Status | Hackathon prototype, not an approved HR system |

Security evidence: `security/security_note.md` (planted injection CONN-133: PASS, 19 December 2026; 7/7 injection evals pass).
