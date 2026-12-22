# BeOnTrack handbook

The single reference for BeOnTrack: what it is, every screen and feature, the rules behind them, how it is built, how to run it, and how to switch it to the real Claude model.
Written on 21 December 2026 against commit `609f34c` plus the changes listed in [section 15](#15-change-log).
Screenshots are in [`docs/screens`](screens) and are re-taken with `node scripts/mockups/shoot.mjs` (see [section 12.6](#126-screenshots-and-mockups)).

**All data is synthetic.** No customer data, production systems, company Jira, real HR records or secrets are used anywhere in this project.

---

## Contents

1. [The product in one page](#1-the-product-in-one-page)
2. [Hackathon context, constraints and decisions](#2-hackathon-context-constraints-and-decisions)
3. [Roles and what each one sees](#3-roles-and-what-each-one-sees)
4. [The appraisal cycle](#4-the-appraisal-cycle)
5. [Goals: types, weights, targets and progress](#5-goals-types-weights-targets-and-progress)
6. [Screens, one by one](#6-screens-one-by-one)
7. [AI features](#7-ai-features)
8. [Security, privacy and fairness](#8-security-privacy-and-fairness)
9. [Architecture](#9-architecture)
10. [Data model](#10-data-model)
11. [API reference](#11-api-reference)
12. [Running, testing and operating](#12-running-testing-and-operating)
13. [Switching to the real Claude model (new API key)](#13-switching-to-the-real-claude-model-new-api-key)
14. [Moving the project to a new machine or Claude environment](#14-moving-the-project-to-a-new-machine-or-claude-environment)
15. [Change log](#15-change-log)
16. [Pending items and known gaps](#16-pending-items-and-known-gaps)

---

## 1. The product in one page

- **Name:** BeOnTrack, Performance & Appraisal Copilot. It was called GoalPilot AI until 17 December 2026.
- **One-sentence pitch:** employees link the Jira work they finish each week to agreed goals, so that at review time the AI drafts a cited self-appraisal, the manager reviews it with an evidence brief, and HR and leaders see progress, while people make every decision and the AI never rates anyone.
- **The weekly habit:** two minutes a week on Home ("This week's work") to check that finished Jira issues are linked to the right goals (they are linked automatically). When the cycle closes, the appraisal is almost ready.
- **Principles:**
  - People decide; the AI drafts, summarises, suggests and explains. It never rates, ranks, compares people, promotes or sets pay.
  - Every AI claim shows its evidence or is labelled unverified or general knowledge.
  - Every role sees only what it is allowed to; sensitive access needs a reason and is logged.
  - Synthetic data only.
- **Logo and colours:** people + arrow + bars logo in navy, teal and orange (files in `frontend/public/brand`). Each goal type has a fixed colour (`typeColor` in `frontend/src/employee.tsx`).

## 2. Hackathon context, constraints and decisions

- **Event:** Alert Enterprise AI Productivity Hackathon, 21–22 December 2026, teams of 5–6, demos at 16:00 on 22 December. The event brief is the PDF "AI Productivity Hackathon 2 Days, Teams of 5–6".
- **Organizer answers (recorded 17 December 2026):**
  - design, UI mockups and rules may be prepared before 21 December (code and seed data were not confirmed);
  - the 20-case minimum counts only AI-behaviour cases;
  - a password-less demo login is acceptable;
  - there is a fixed code-freeze time (exact time not yet known).
- **Decisions the team owner made (keep them unless they change them):**

| Date | Decision |
|---|---|
| 17 Dec 2026 | Appraisal-first product; Python stack (FastAPI, Pydantic, SQLAlchemy, MCP Python SDK) |
| 18 Dec 2026 | Starter code before the event; HR may open an employee record only with a stated reason, audit-logged; profile edits need HR approval |
| 19 Dec 2026 | Postgres 17 for the demo database; goal progress = target vs actual; four goal types; History menu is HR only; Leadership profiles: HR sees profile only; goals optional for executives |
| 19 Dec 2026 | **No Anthropic API billing, no Ollama, no model downloads** for the hackathon. Evals use answers recorded in the Claude Code session and replayed through the app |
| 20 Dec 2026 | Learning guide (library + general knowledge, labelled) and Reminders (in-app; email designed but off) |
| 21 Dec 2026 | Private personal GitHub repo (confirm with organizers that this is allowed); reopened-Jira notice; HR organisation CSV import/export; Learning guide tools (study notes, flashcards, practice, weak areas, smarter search, sources panel); hostname access |
| 21 Dec 2026 | A new Claude API key for the hackathon is expected; [section 13](#13-switching-to-the-real-claude-model-new-api-key) is the switch-over procedure |

- **Repository:** https://github.com/hardysaini-spec/BeOnTrack (private). Local copy `E:\BeOnTrack`, branch `main`.
- **Design documents:** *BeOnTrack Appraisal Blueprint* v2.4 (this release) with mockups v2.4; earlier versions v2.1–v2.3 and the v1.x team blueprints are kept for history.

## 3. Roles and what each one sees

Everyone is an employee first: every role has Home, My goals, Jira evidence, Self-appraisal, Learning guide and Reminders. Extra menus depend on the role.

> **Which demo users exist:** the local database was reorganised on 21 December 2026 into four people: Anshul Demo (manager, `anshul.demo`), Amit Demo and Harpreet Demo (his reports, Jira accounts acc-employee and acc-kai) and Prerna Demo (HR, `prerna.demo`, outside the reporting line so not drawn on the organisation chart). There is no executive. The table below describes the roles using the original names (`employee.demo`, `manager.demo`, `hr.demo`, `executive.demo`), which `python -m app.seed --reset` and the automated tests still create. See [Reorganising the local database](#reorganising-the-local-database).

| Role (demo user) | Extra menus | Can see | Cannot see |
|---|---|---|---|
| Employee (`employee.demo`) | none | Own goals, evidence, appraisal, learning material, reminders | Anyone else's data |
| Manager (`manager.demo`; reports: Employee, Priya, Kai, Sam and Leo Demo) | Team reviews | Direct reports' goals and progress; their appraisals **after submission**; can agree goals, modify goal weightage, review, brief, remind | People who are not their direct reports; drafts before submission |
| HR (`hr.demo`) | Cycle dashboard, Organisation, Profile requests, HR documents, History | Workflow counts for every team, with a progress tree per team; org chart with cycle stage; an employee record **only with a stated reason, audit-logged**; profile requests; the audit trail | Leadership team members' goals, evidence, appraisal or rating (profile only) |
| Executive (`executive.demo`, `kaval.demo`) | Company view, Organisation (view only) | Company-level counts; managers behind on each cycle step; each team's managers; the organisation structure | Any employee's appraisal data; no one is ranked; cannot change the organisation |

- **Landing page:** Employee → Home, Manager → Team reviews, HR → Cycle dashboard, Executive → Company view.
- **Leadership team** (department "Leadership": Executive Demo, CTO, CCO): goals and the self-appraisal are optional; HR sees profile only.
- **Demo sign-in:** with `DEMO_MODE=true` the sign-in page offers the four demo users with no password. With `DEMO_MODE=false` demo sign-in returns 404.
- **Demo organisation:** 68 people in six departments: Development 30, CS/PS 12, Sales & Marketing 11, IT 8, HR 4, Leadership 3. 202 goals; 59 mock Jira issue snapshots.

## 4. The appraisal cycle

The Q4 2026 cycle (fiscal year 2026), set by HR. The app clock is fixed at `BEONTRACK_TODAY` (default 21 December 2026) so the demo and evals are repeatable.

| Step | Date | Who |
|---|---|---|
| Goals agreed | 9 October 2026 | Employee proposes, manager agrees |
| Check-in | 13 November 2026 | Employee and manager |
| Self-appraisal window | 14 December 2026 – 8 January 2027 | Employee drafts (AI-assisted) and submits |
| Manager review | by 22 January 2027 | Manager reviews with an AI evidence brief |
| Acknowledge | by 29 January 2027 | Employee acknowledges the review |

Self-appraisal states shown on Home: Not started → Draft → Submitted → Reviewed → Acknowledged. HR and the executive see counts per stage, never content (HR can open a record with a reason).

## 5. Goals: types, weights, targets and progress

- **Four goal types** (stored in the `goal_types` master table and `Goal.category`):

| Type | What belongs there | Colour |
|---|---|---|
| Customer Success | Customer stories and bugs: fixes, escalations and outcomes customers notice. Jira Bugs and Stories are suggested here | blue |
| Organization Goals | Improvements in the product, processes and the team | orange |
| Personal Goals | Your own learning, for example AI tools and setups | teal |
| Future Goals | Upcoming work you are preparing for, for example HSC App features | yellow |

- **Goal weightage** is shown as a number with the word "weightage" (it was "pts" before 21 December 2026) and the weightages of all of a person's goals (every goal type together) add up to **at most 80**. Adding, resubmitting or modifying a goal that would go over 80 is refused with a message saying how much is left (for the employee, the manager and anyone else); lowering a weightage is always allowed. The original seeded demo people still have goals adding up to 100 (for example Employee Demo 40 / 30 / 15 / 15), which is allowed until they are lowered.
- **Draft goals:** an employee proposes a goal (on My goals, or in the Learning guide as a draft Personal Goal). It stays a draft until the manager agrees it in Team reviews. Drafts don't count toward progress, tips, the appraisal or HR and executive counts. The owner can remove a draft with no linked evidence; its Learning guide material goes with it.
- **Targets and progress (target vs actual):**
  - A goal may carry a measurable target: what is measured, a baseline, a target and an optional unit. "Lower is better" works too (for example 120 min → 60 min).
  - Progress % = (actual − baseline) / (target − baseline), clamped to 0–100.
  - The employee records actual values on active or at-risk goals; completed and closed goals keep their last value.
  - The manager agrees or changes targets; the owner may set one only while the goal is a draft.
  - Progress is labelled "not a rating" and is never turned into one by the app or the AI.
- **Home "Goal progress"** shows one row per type: weight, a bar, and progress %; the headline is the weighted overall %.
- **Stale goals:** the coach reminds the employee after 14 days without new evidence.

## 6. Screens, one by one

### 6.1 Sign in
![Sign in](screens/01_sign_in.png)
- Four demo role cards (Employee, Manager, HR, Executive) with what each sees; "Continue as …" signs in with no password in demo mode.
- Left panel: what BeOnTrack does for employees and managers, and for HR and leaders.
- Below 900 px wide the left panel is hidden.

### 6.2 Employee Home
![Employee Home](screens/02_employee_home.png)
- **Header:** greeting, date, cycle and window, cycle chip and "Synthetic demo data" marker.
- **Reopened in Jira notice** (when it applies): a linked issue that was done when linked and is now unresolved in Jira. Shows the issue, goal, when it was linked and reopened, and an **Unlink** button. It disappears for both the employee and the manager as soon as either unlinks, or when Jira shows the issue resolved again. The message names who really unlinked it.
- **Goal progress:** one row per type (weight, bar, %) and the weighted overall %. A link shows proposed goals waiting for the manager.
- **Three tiles:**
  - Jira issues linked: total, done / in progress / other, and a donut by type (dark = done, light = in progress; hovering highlights both shades of a type).
  - Unlinked this week: resolved Jira issues not yet linked, with the % linked.
  - Self-appraisal: state and steps done (1/4 …), with open follow-up questions.
- **Stay on track:** today and this week counts; **follow-ups** (fixed rules: link resolved issues, answer follow-up questions, at-risk goals, goals not updated for 14+ days), each with a button; **AI tips** (up to three, labelled AI suggestion, with a fixed-rule fallback; "New tips" refreshes).
- **This week's work:** resolved Jira issues assigned to you this week, each linked automatically; click one to change its goal.
- **Cycle timeline:** the five steps with dates and progress.
- **Sidebar:** menu, unread reminder badge, profile card (✎ to request a profile change, DEMO MODE marker, Sign out). Only the menu scrolls, so Sign out is always visible.

### 6.3 My goals
![My goals](screens/03_my_goals.png)
- Every goal starts **closed** (an arrow on each goal opens it; **Expand all** / **Collapse all** at the top). A closed goal shows its type, success criteria, points and chips; opening it shows progress and the linked Jira issues with role, weightage and your manager's decision.
- Goals grouped by type with weight, progress against target, metric (baseline → target, actual), status (active, at risk, completed, draft) and evidence (the linked Jira issues, with role and weightage).
- Propose a draft goal per type; record a new actual value; set a target while the goal is a draft; remove a draft.

### 6.3b My goals: the goal sheet (replaces the older goals screen)
**My goals** in the menu is now the goal sheet screen. The older screen (goal agreement with the manager, edit and delete requests) is no longer in the menu and nothing links to it. Its code and data stay in the repository and the database.
- **Count chips:** the chips at the top (Agreed, With manager, Not submitted, Rejected) filter the list when clicked; click the same chip again to show everything.
- **What it shows:** goal types, the goals under each, a multi-line description of each goal and its **weightage**. Weightage is always a **multiple of 5** (a dropdown, 0 to 80) and all weightages together add up to at most **80**.
- **One source for every screen:** saving the sheet (or applying an AI recommendation) creates and updates the person's goals for the current cycle (`goal_plan.sync_goals`). Jira evidence, the self-appraisal, the manager's Jira approvals, the home page and reminders all read those goals, so they stay in step. A goal changed on the sheet is updated in place, so its linked Jira issues stay. Goals from the older screen, and goals removed from the sheet, are closed; their Jira links and appraisal claims move to the closest goal on the sheet (same goal type first), so no evidence is lost. Goals made from the sheet count as agreed (there is no manager agreement step on this screen).
- **Role:** shown read-only. It is taken from the person's **department** (then team and title) unless **HR** sets it: Organisation → open a person → *Goal role* (`PUT /api/hr/people/{id}/goal-role`, HR only; empty = back to the department). Roles: Development, QA, Customer Success, Manager, Customer Success Manager, HR, Other.
- **✦ Recommend goals:** runs the AI in the backend for the person's role and department and compares its answer with the sheet on file. It then shows either the list of changes (weightage changes, descriptions it would add) with **Apply changes**, or **No change is required**. Nothing is saved until the person applies. With no sheet yet, the AI proposes a whole one. There is no fixed-rule answer on this button: if the AI cannot answer, the person gets a 503 message and nothing changes. The panel says whether a live AI model or the offline stand-in (`MODEL_PROVIDER=fake`) answered; to use the live model set it up as in section 13.
- **Template for Goals and types (HR only):** HR uploads an Excel goal sheet under **HR documents → Template for Goals and types** (`POST /api/hr/goal-template`), then presses the single **Apply** button, which gives everyone the template as their goal sheet, replacing sheets they already have (`POST /api/hr/goal-template/apply-all` with `replace_existing`; a confirm dialog says so; executives are left out; the AI is asked once per role, not once per person). Only the goal types and goal names are kept; weightage, descriptions, ratings and comments in the file are not used, and the AI then recommends each goal's description and weightage for the person's role. Employees and managers get a 403 and the My goals screen has no import button. A person with no sheet who presses Recommend goals gets the template's goal types. Applying replaces their sheet; the older one is kept inactive.
- **Edit by hand:** type names, goal names, descriptions and weightage can be changed; goals and types can be added or removed.
- **How the AI is taught:** [backend/data/skills/role-goals/SKILL.md](../backend/data/skills/role-goals/SKILL.md) (edited without a restart; `ROLE_GOALS_SKILL_FILE` overrides the path). Output is checked in code (known type names, no rating or pay words, multiples of 5 adding up to 80).

### 6.4 Jira evidence
![Jira evidence](screens/04_jira_evidence.png)
- The query that finds your issues is shown **read-only** at the top (it cannot be edited). The table lists issues you worked on (assignee now or before, commented, logged work, changed status, reporter, watcher) with **Jira status**, **Resolved**, **Status** (linked to which goal type, or "Needs a goal") and **Manager status** (Pending, Approved or Request changes). Click an issue to open its popup.
- In the popup: pick the goal, your contribution role (owner, implementer, reviewer, investigator, coordinator or mentor) and an optional note. Linking records whether the issue was done at the time (`linked_as_done`).
- Issues with text that looks like an instruction to the AI are flagged and kept out of AI input (see CONN-133 in [section 8](#8-security-privacy-and-fairness)).
- If Jira is unavailable, the page says so; goals and progress updates still work.

### 6.5 Self-appraisal
![Self-appraisal](screens/05_self_appraisal.png)
- **Submit rule:** the self-appraisal can be submitted only when the manager has decided on everything: every goal agreed or rejected and every Jira link approved or rejected. Until then Submit is greyed out and says how many are still waiting; the server refuses it with a 409 as well. Redraft stays visible (disabled once submitted).
One section (changed 21 December 2026): the AI describes each task, you edit the text, and the appraisal is drafted from it.
- **Drafted by an agent** (22 December 2026): ✦ Draft / Redraft with AI runs a small agent that plans, calls read-only tools (`get_my_goals`, `get_goal_evidence`, `get_my_appraisal`), reads each result and decides the next step, then writes the draft. It recovers from tool errors (an unknown tool, a goal that is not yours, an invalid step), may cite only evidence it actually read, stops after 10 steps, and only ever saves a draft: you review and submit. If it cannot finish, the single-call draft runs instead. **How the AI drafted this** under the heading shows the plan and each tool call (no record text). `APPRAISAL_AGENT=false` turns the agent off. Code: `backend/app/ai/appraisal_agent.py`; tests: `backend/tests/test_appraisal_agent.py`.
- **Your self-appraisal:** laid out as a tree like My goals: goal type → goal (success criteria, weightage, outcome, how many issues your manager approved) → each linked Jira issue with a short description (2–3 sentences), its weightage and the manager's decision. Nodes open and close with their arrows.
  - **The first time you open it with linked work, the AI drafts it automatically.** After that **✦ Redraft with AI** (top right, with **Submit self-appraisal** beside it) runs it again. The button writes the missing descriptions and then drafts the appraisal in one click, so there is a single place for AI and drafting (**✦ Redraft with AI** afterwards). On each issue **✦ Draft with AI** / **✦ Rewrite** redoes just that one; **✎ Edit** / **Write** lets you change or write the text yourself (up to 300 characters).
  - Each description shows where it came from: **AI draft**, **Fixed rules** (when the AI was unavailable or its text failed the checks) or **Your words**.
  - The AI sees only the issue's summary, type, status and resolved date, your contribution role and note, the goal, and the newest three **Jira comments** (the demo comments are random dummy data from `scripts/add_dummy_jira_comments.py`); **never the Jira description text**. A comment that looks like an instruction is dropped. Its text is checked in code: at most 3 sentences and 70 words, no number that is not in the records, no rating, ranking, pay or comparison words; anything else is replaced by a fixed-rule sentence.
  - Issues flagged for instruction-like Jira text are listed but kept out of the AI and the appraisal.
  - Descriptions lock when the self-appraisal is submitted. Only the owner sees and edits them here.
- **The draft:** built only from your goals' own records, using your descriptions as the wording of each claim. Each claim cites its Jira issue. Outcome labels per goal come from fixed rules. If you edit a description after drafting, **Submit** redrafts first, so what you submit always contains your latest edits.
- **No follow-up questions** are shown any more (removed 21 December 2026 at the product owner's request). The AI still never invents impact when evidence is missing; the API keeps the field for the MCP tool and tests.
- You own the text; **Submit** locks a version; after the manager's review you **Acknowledge** it.
- Requests for a rating, a ranking, a comparison or pay are declined in code before any model call.

> **Goal type names (21 December 2026):** "Own Goals" is now **Personal Goals** and "Company Goals" is now **Organization Goals**. Existing goals and the goal type list were renamed in the database automatically; the screenshots and the original eval cases still show the old names.

### 6.6 Learning guide
> **Hidden for now (21 December 2026):** the Learning guide is not in the menu for any role. Its code, API and tests are unchanged; to bring it back, add `["learn", "Learning guide"]` to the tabs in `frontend/src/App.tsx`.

For every goal (best for Own and Future Goals) there are six tools, plus **Ask the guide** and the **Learning library**. Every answer is built from the learning library (RAG) and shows its **Sources**.

| Plan | Study notes |
|---|---|
> The Learning guide is hidden in the app's menu (its code stays); these screenshots are from 21 December 2026 and are not retaken by `shoot.mjs`.

| ![Plan](screens/06_learning_plan.png) | ![Study notes](screens/07_learning_study_notes.png) |

| Flashcards | Quiz |
|---|---|
| ![Flashcards](screens/08_learning_flashcards.png) | ![Quiz](screens/09_learning_quiz.png) |

| Practice | Weak areas |
|---|---|
| ![Practice](screens/10_learning_practice.png) | ![Weak areas](screens/11_learning_weak_areas.png) |

![Ask the guide with the Sources panel](screens/12_learning_ask_sources.png)

- **Your goals:** cards for each goal (type, title, plan progress or "No library match yet"). "Propose" creates a draft Personal Goal you can learn on straight away.
- **Plan:** 3–6 weekly steps, each "From the library" (with a citation) or "General knowledge". Tick steps as done; **log a finished step as evidence** on the goal (draft text you edit first).
- **Study notes:** key points, a worked example, common mistakes and self-check questions, each cited.
- **Flashcards:** 6–10 cards; click to flip; mark **Knew it** or **Review again**; counts are saved per goal.
- **Quiz:** multiple-choice questions from the library. **Marked by the app, not the AI**, with the right answer and its source.
- **Practice:** a hands-on task with success criteria. Paste your attempt (up to 6,000 characters) for feedback per criterion (met / partly / not yet), what works and what to improve. **No score**, and it is not used in appraisals. Attempts that look like a password or key are refused before reaching the AI.
- **Weak areas:** sections you missed in quizzes or marked "review again", worst first, with AI next steps (fixed-rule fallback).
- **Ask the guide:** free questions; answers come from the library first, anything else is labelled general knowledge.
- **Sources panel** (under every answer): sections found, how well each matched (bar), whether the AI cited it, and any search keywords the AI added.
- **Learning library:** five generic starter documents written for the demo (PowerShell automation, Python automation, Git basics, JQL basics, rules-engine concepts) in `backend/data/learning`. They are not Alert Enterprise product documentation; the team adds approved material as new Markdown files.

### 6.7 Reminders
![Reminders](screens/13_employee_reminders.png)
- **Inbox:** reminders to you (unread badge in the menu), mark done or dismiss; **AI "What to do first"** summarises the inbox.
- **New reminder:** pick who and the topic. To a report: review and update goals, update goal progress, link this week's Jira work, start or submit the self-appraisal, other. To a manager: agree draft goals, review a submitted self-appraisal, other. Then **Draft with AI** writes the message from facts the app computes ("Based on: …"); edit, then send.
- **Who to remind (AI):** suggestions with a reason and the facts behind them; "Use" fills the form.
- **Who can remind whom:** HR → anyone; manager → their reports; employee → their own manager. One reminder per person and topic per day. In-app only (email designed but off).

### 6.8 Profile change request
![Profile request](screens/14_profile_request.png)
- ✎ on the sidebar card opens "Edit my profile": name, title, location, phone, photo. Changes go to HR for approval ("Change pending HR approval" shows meanwhile); you can withdraw a pending request.
- **HR people** (decided 21 December 2026): their own changes apply straight away, with no approval step. The button reads **Save changes**; the change is still recorded with before and after values, shows as "Applied directly" under Profile requests → Decided, and is audit-logged (`profile.self_applied`).

### 6.9 Manager: Team reviews and report goals
![Team reviews](screens/15_manager_team_reviews.png)
![Report goals](screens/16_manager_report_goals.png)
![Jira approvals](screens/15b_manager_jira_approvals.png)
- Assigned reviewees only. Submitted appraisals open with an **AI review brief** (neutral evidence summary, gaps and questions; never a rating suggestion). The manager writes feedback, can **Request clarification** (the employee then sees a follow-up on Home), saves a draft and submits the assessment. The review form has **no rating field yet**: the database has a `rating` column for a manager-entered rating, and the mockup shows one, but the app does not offer it (see [section 16](#16-pending-items-and-known-gaps)).
- **Goals** for each report: progress against target, agree draft goals, **Modify** a goal's weightage (a reason is always required and is logged).
- **Manager weightage:** a manager changes a weightage in steps of 5 only, from 5 to 80, never 0 (a dropdown on Team reviews; the server refuses anything else).
  - **Modify on a proposed (draft) goal sends it back to the employee** with your recommended weightage and reason. The goal does not change yet; **Agree goal** is off while the Modify form is open and while the goal is with the employee. The employee sees "Your manager recommends N weightage" on My goals, a Home reminder, and can **Resubmit to manager** accepting it or with their own number; the goal then returns to you ("Resubmitted · waiting for you") and can be agreed. Goals back with the employee do not count in the Team reviews badge.
  - **Modify on an agreed goal** changes the weightage straight away (the employee sees it on My goals). Endpoints: `PUT /api/goals/{id}/weightage`, `POST /api/goals/{id}/resubmit`; columns `goals.awaiting`, `recommended_weight`, `manager_reason`.
  - The Review card on Team reviews appears only after you open a submitted appraisal.
- **When a goal needs the manager's approval.** A goal nobody has agreed yet is edited or removed by the employee at once, with no approval. Once the manager has **agreed** it, the employee's **Edit goal…** (title, description, weightage, with a required reason) and **Delete goal…** both go to the manager as requests. The goal stays unchanged until the manager approves: the goal row shows "N change requests" or "N deletion requests", with **Approve change** / **Decline…** (comment required), and the employee sees a note with **Withdraw** while it waits and the manager's comment if declined. A change must keep the person's total weightage at or under 80 (checked when asked and again when approved). The manager's own **Modify** still changes an agreed goal directly. Endpoints: `PUT /api/goals/{id}`, `POST /api/goals/{id}/change-decision`, `/change-withdraw`.
- **Only the employee deletes goals. The manager rejects proposed goals instead.** The manager sees **Reject…** (with a required reason) on a goal the employee proposed. The goal is marked **Rejected**, stays visible to the employee with the reason, no longer counts in totals or the Team reviews badge, and cannot be agreed or modified; the employee then deletes it (**Delete goal**) or proposes a new one. A manager cannot delete a goal, and an agreed goal cannot be rejected (use **Modify**). The employee deletes an agreed goal with **Delete goal…** and a reason; that goes to the manager, who sees "N deletion requests" and either **Approve deletion** (the goal, its progress, Jira links and learning material are deleted) or **Decline…** (comment required, shown to the employee). The employee can withdraw a waiting request. A goal that is part of a submitted self-appraisal cannot be deleted. Endpoints: `POST /api/goals/{id}/reject`, `/delete-request` (employee only), `/delete-decision` (manager), `/delete-withdraw`; every step is in the audit log.
- The manager's own Home works like the employee's and also shows the reopened-Jira notice for reports' issues.

![Manager Home](screens/17_manager_home.png)
![Manager reminders with AI draft](screens/18_manager_reminders.png)

### 6.10 HR: Cycle dashboard
![HR cycle dashboard](screens/19_hr_cycle_dashboard.png)
![HR team progress tree](screens/19b_hr_team_progress.png)
- Workflow counts: in cycle, self-appraisals submitted and manager reviews done, in total and per team (the Acknowledged column and card were removed on 21 December 2026). Every team shows its counts, small teams included: HR already sees each person's stage on the Organisation chart (decided 21 December 2026). The executive company view shows every team too (counts only, managers named in its drill-downs).
- **Team progress tree:** click a team row to open its reporting tree under the table. Each person shows their goals (agreed, submitted and waiting for the manager, or back with the employee), their self-appraisal stage and whether their manager's review is pending, in progress or done. Under each manager: how many direct reports they have, reviews pending and done, goals waiting for their agreement and Jira links waiting for their approval (all direct reports, including those in other teams). Arrows open and close each manager's branch. Workflow status only: no goal text, appraisal text, feedback or ratings; Leadership members show their profile only. Opening a team is audit-logged (`hr.team_progress`). Endpoint: `GET /api/hr/cycle-dashboard/teams/{department_id}`.

### 6.11 HR: Organisation
![Organisation, web view](screens/20_hr_organisation_web.png)
![Organisation, chart view](screens/21_hr_organisation_chart.png)
- **Web** (radial) and **Chart** views; each person shows their cycle stage; the department chips dim everyone outside that department.
- **Search** by name or job title (HR and executives): each new search selects the first person found (the Web view lights their reporting line and the side panel shows them), opens any closed branch that holds a match, and scrolls to it, in whichever chart it is; the box shows how many people were found, or "No one found". Clearing the search clears the selection.
- **Chart** (redrawn 21 December 2026): a top-down reporting tree per person at the top of the organisation (the main chart, then e.g. Kaval Demo's), with connector lines. It follows managers, not departments, because reporting lines cross departments (a Development manager runs the DevOps and Database teams); each card shows its department and team. Reports who manage nobody are stacked in one column under their manager, so the chart stays narrow; wider charts scroll sideways and open centred on the top person. ▾ / ▸ under a manager hides or shows their branch (branches of more than 8 people start closed).
- Hover a person for **+** (add a person below them, or move an existing person there, with a loop check) and **−** (remove; for a manager: Yes = their reports move to the manager's manager, No = pick a new manager).
- Removal is a soft delete. The top of the tree and the four demo sign-in accounts are protected.
- **Open employee record** (goals, Jira work, self-appraisal, manager review, rating) opens directly and is audit-logged (no reason is asked; the log records a standard reason). Leadership members show their profile only.
- **View details (HR):** on the Cycle dashboard, a team's progress list shows a **View details** button next to anyone whose self-appraisal is submitted or further along. It opens the employee record in a popup (it opens directly; the view is logged) with every goal, Jira evidence and approval, the self-appraisal and the manager's review, and the Download button.
- **Download (HR):** in the employee record, once the employee has submitted, **⇩ Download** saves the complete self-appraisal (goals, Jira evidence with the manager's approvals, claims, the manager's review and any rating entered by the manager) as one HTML file that can be printed to PDF (`GET /api/hr/people/{id}/record/download?reason=`; HR only, never for the leadership team; logged as `hr.record_download`).
- **Export CSV / Import CSV** keeps managers and details in sync with the HR system:

![Organisation import preview](screens/22_hr_org_import_preview.png)

- Columns: `employee_id`, `name`, `manager_id` (required); `title`, `department`, `team`, `location`, `start_date`, `status` (optional). `employee_id` is the BeOnTrack user name.
- The preview lists manager moves, other updates, new people, returning people (removed in BeOnTrack but active in the HR file) and leavers, and blocks the import on any error: unknown managers or departments, reporting loops, duplicate IDs, protected accounts, bad dates.
- **Apply** works only for the exact file previewed (SHA-256 match), applies everything at once and audit-logs each change. People not in the file stay as they are.
- Sample files: `docs/samples/org` (current export, a clean import and one with errors).

### 6.12 HR: Profile requests, HR documents and History
![Profile requests](screens/23_hr_profile_requests.png)
![HR documents](screens/24_hr_documents.png)
![HR documents search with a cited AI answer](screens/24b_hr_documents_search.png)
![History](screens/25_hr_history.png)
- **Profile requests:** approve, change (with the changed values) or reject (reason required). HR's own changes apply directly and never wait here (a request an HR person sent before 21 December 2026 can be decided by them). Approved photos show in the org chart.
- **HR documents:** the Q4 2026 cycle guide, goal-setting guidelines, manager review checklist, fair-review guidance, self-appraisal template and the employee data and AI notice (`backend/data/hr_docs`).
  - **✦ Search** (AI search, 21 December 2026): the bar at the top answers from these six documents only (RAG). The best sections are found in code (BM25; common variants count as the same word, see `ALIASES` in `backend/app/hr_library.py`). **Search by meaning** comes from the HR search skill `backend/data/skills/hr-doc-search/SKILL.md`: its *Meaning groups* table widens every search in code ("How much should each goal count?" also searches weight, priority, 100% and finds Weights), and when a search still finds fewer than two sections the AI reads the whole skill and suggests search keywords (used only to search, validated in code: short words, no names, nothing about a person). The screen shows what else was searched ("Also searched for … (from the HR search guide)" / "(AI keywords)"). The AI answers from those sections, and every part cites the sections it used (checked in code). Under the answer, **Sources** lists the cited sections with the search words highlighted; the whole row, or a citation, opens the document at that section. If the documents don't cover the question it says so instead of guessing. Questions about the rating *process* ("Ratings") are answered; a request to rate, rank, promote or pay a person is declined in code before any model call. If the AI is unavailable, the matching sections are shown instead. The plain keyword list was removed from the screen (`GET /hr/documents/search` remains in the API).
- **History** (HR only, last in the menu): the audit trail of actions.

### 6.13 Executive: Company view and Home
![Company view](screens/26_exec_company_view.png)
![Managers behind on a cycle step](screens/26b_exec_step_managers.png)
![A team's managers](screens/26c_exec_team_managers.png)
![Organisation, view only for executives](screens/26d_exec_organisation.png)
![Executive Home](screens/27_exec_home.png)
- Company-level counts: self-appraisals submitted, reviews done and acknowledged (the Goals with evidence tile was removed on 21 December 2026); cycle progress funnel; goal status; goals by type. No employee is named, rated or ranked.
- **Cycle progress steps are clickable** (21 December 2026): each step (in the cycle, self-appraisals submitted, manager reviews done, acknowledged) opens **Managers behind on** that step: every manager with direct reports not yet past it, most behind first, with their reports' status (without agreed goals and goals waiting for them, not started / draft, reviews pending / done, not acknowledged); the chosen step's status is highlighted. **Managers only**: employees are never named. `GET /api/exec/steps/{step}/managers`.
- **Teams** table like HR's cycle dashboard: people, self-appraisals submitted and manager reviews done for every team (no under-5 hiding since 21 December 2026, product owner's decision). Click a team to see its **managers** as a tree, each with the same counts over their direct reports. `GET /api/exec/teams/{department_id}/managers`. Both drill-downs are audit-logged.
- **Organisation** (view only, 21 December 2026): executives get the same Web and Chart views of the organisation, structure only (names, titles, departments, reporting lines). They see no one's appraisal stage or goal count, and there is no +, −, import, export or employee record: only HR can change the organisation (the API refuses every change with 403).
- Goals and the self-appraisal are optional for the Leadership team, and the app does not nag about them.

### 6.14 Phones
| Sign in | Home | Learning guide | HR cycle |
|---|---|---|---|
| ![](screens/28_mobile_sign_in.png) | ![](screens/29_mobile_home.png) | ![](screens/30_mobile_learning.png) | ![](screens/31_mobile_hr_cycle.png) |

Below 760 px wide the sidebar becomes a top bar: logo, profile (✎ and Sign out) and a sideways-scrolling menu. Cards stack in one column and wide tables scroll inside their card.

## 7. AI features

All model calls go through one provider interface (`backend/app/ai/provider.py`) chosen by `MODEL_PROVIDER`: `claude` (real model), `ollama` (local model) or `fake` (offline stand-in for development; simple, rule-built answers). Every flow validates the model's answer in code and has a safe outcome if the model is unavailable.

| # | Feature | Where | Input to the model | Output checks in code | Fallback |
|---|---|---|---|---|---|
| 1 | Self-appraisal draft | Self-appraisal | The employee's own goals, linked Jira snapshots (allowlisted fields), contribution notes, progress | JSON schema; every claim cites its own goal's records or is unverified; no numbers or dates not in the records; no sole ownership of shared work; rating, pay and comparison words blocked | 503 "model unavailable"; evidence work continues |
| 1a | Self-appraisal agent (default) | Self-appraisal → ✦ Draft / Redraft with AI | Step by step: the agent plans, then calls read-only tools (`get_my_goals`, `get_goal_evidence`, `get_my_appraisal`) over the same authorised records and reads each result | Each step is schema-validated JSON; tool errors (unknown tool, someone else's goal, invalid step) go back to the agent as observations; a claim may cite only evidence the agent read for that goal, else unverified; at most 10 steps; only a draft is saved | The single-call draft (row 1); 503 if the model is down |
| 1b | Jira work descriptions | Self-appraisal (same section as the draft) | Allowlisted snapshot fields, the employee's role and note, the goal (never the Jira description) | One per item sent; ≤ 2 sentences, ≤ 45 words; no numbers not in the records; rating, pay and comparison words blocked | Fixed-rule sentence per item |
| 2 | Manager review brief | Team reviews | The submitted appraisal and its evidence | Neutral summary only; no rating suggestion | 503 |
| 3 | Stay-on-track tips | Home | Own goals and evidence counts only (no Jira text) | 1–3 tips, own goals only, ≤ 35 words, no rating/ranking/pay/comparison language | Fixed-rule tips |
| 4 | Learning plan | Learning guide | Library passages (BM25) | Citations must be passages sent; others labelled general | 503 |
| 5 | Study notes | Learning guide | Library passages | Same citation check | 503 |
| 6 | Flashcards | Learning guide | Library passages | At least 4 valid cards, each with a real source | 503 |
| 7 | Quiz | Learning guide | Library passages | Questions validated; **marking is done in code** | 503 |
| 8 | Practice task and feedback | Learning guide | Passages; the attempt (secrets refused first) | Feedback per criterion, no score | 503 |
| 9 | Weak-area next steps | Learning guide | Missed sections | Steps cite real sections | Fixed-rule steps |
| 10 | Ask the guide | Learning guide | Question + passages | Citation check | 503 |
| 11 | Smarter search (query rewriting) | Learning guide | The question, only when the plain search finds fewer than 2 sections | ≤ 8 short keywords, used only for search | Plain search results |
| 12 | Reminder draft | Reminders | Facts computed in code from records the sender may see | ≤ 70 words; no rating, pay, threat or new numbers | Fixed template |
| 13 | Who to remind | Reminders | Candidates and facts from fixed rules | Only listed people and topics | Fixed-rule list |
| 14 | Inbox summary | Reminders | The user's own reminders | No new facts | Fixed-rule summary |
| 15 | HR documents AI search | HR documents → ✦ Search (HR only) | The question + the best HR document sections (BM25) | Every part must cite a section that was sent, or it is dropped (no general knowledge); parts judging a person dropped; personal rating/pay requests declined before the call; "not covered" when nothing is left | The matching sections, without an AI answer |
| 16 | HR search keywords | Inside ✦ Search, only when fewer than 2 sections match | The question + the HR search skill | 3–8 short lower-case keywords; names, long phrases and judgements about people dropped; never shown as an answer | The plain search (question words + the skill's meaning groups) |

- **RAG over HR documents:** `backend/app/hr_library.py` splits `backend/data/hr_docs` into sections and searches them with the same BM25 code (`library.Bm25`), after dropping question words such as "documents" and "policy". `backend/app/ai/hr_docs.py` answers from those sections only.
- **RAG:** `backend/app/library.py` is a pure-Python BM25 index over the library's Markdown sections (minimum score 1.5; for short queries more than half the words must match). Retrieved passages are the only material the model may cite.
- **HR search skill:** `backend/data/skills/hr-doc-search/SKILL.md` teaches the HR documents search which words mean the same thing (meaning groups, rules, worked examples). Read on every search and re-read when the file changes, so no restart is needed; override the path with `HR_SEARCH_SKILL_FILE`. Its meaning groups work offline in code; the AI keyword step (`hr_docs_search` flow) runs only when a search finds fewer than two sections. Editing the skill changes that flow's prompt version hash.
- **MCP server and Skill:** `backend/app/mcp_server.py` (stdio) exposes `get_my_goals`, `get_goal_evidence`, `search_jira_candidates`, `get_my_appraisal`, `get_stay_on_track` and the draft-only `draft_self_appraisal`. No tool takes a user ID: the caller comes from a signed context (`python -m app.mcp_context <user>`). The Skill is `skills/beontrack-appraisal/SKILL.md`.
- **Tracing:** every model call is logged as metadata only (flow, model, prompt version, latency, tokens, outcome) to `backend/logs/ai_calls.jsonl`; prompts and outputs are not logged. `AI_TRACE=off` disables it (tests do this).
- **Prompt versions:** each prompt's version is a hash of its text. Changing a prompt changes the hash, so replayed eval answers for it go stale and must be re-recorded (see [section 12.4](#124-evals)).
- **AI inventory card:** [docs/AI_INVENTORY.md](AI_INVENTORY.md).

## 8. Security, privacy and fairness

The full note is [security/security_note.md](../security/security_note.md). In short:

- **Authentication:** signed session cookie (`SESSION_SECRET`, 32+ characters) and a CSRF cookie `bot_csrf` that must be echoed in the `x-csrf-token` header on every change. Demo sign-in only with `DEMO_MODE=true`.
- **Authorisation:** every query is scoped to the caller (own records; manager → direct reports, after submission for appraisals; HR → counts, records with a reason; executive → aggregates). Cross-employee access returns 404.
- **Prompt injection:** Jira text is data, never instructions. Issues with instruction-like text are flagged and excluded from AI input. The planted test issue **CONN-133** passes end to end; 7/7 injection evals pass.
- **Guards before and after the model:** rating, ranking, comparison and pay requests are declined before any model call; outputs are checked for those words, invented numbers and citations.
- **Secrets:** never in code, the repo or chat. The Claude key is an environment variable only. Practice attempts that look like keys or passwords are refused before reaching the AI.
- **Fairness:** no AI ratings or rankings; team counts are shown for every team on the HR and executive views (product owner's decision, 21 December 2026; small-team suppression, eval AP-21, is no longer applied); executives see counts and managers' workflow status, never an employee's name; executives see aggregates only; Leadership profiles are protected from HR record access.
- **Audit:** HR record access (with reason), profile decisions, goal changes, links and unlinks, org changes and imports are written to `audit_logs` and shown in History.
- **Network:** the backend listens on `127.0.0.1:8000` only; the dev frontend on port 5173 answers only to this computer's names, localhost and IP addresses. With `DEMO_MODE=true` anyone who can reach the address can sign in as a demo user, so use it only on a trusted network with synthetic data.
- **Data notice for employees:** `backend/data/hr_docs/06-employee-data-and-ai-notice.md`.

## 9. Architecture

```
Browser (React + TypeScript, Vite)  ──/api──►  FastAPI backend (Python 3.12)
                                                 ├─ services / security / progress / learning / reminders / org_sync / reopened
                                                 ├─ ai/  provider (claude | ollama | fake), self_appraisal, coach, guide, nudge, guards, tracing
                                                 ├─ library.py (BM25 RAG over backend/data/learning)
                                                 ├─ jira_adapter/ (mock CONN and HR projects; cloud stub)
                                                 └─ SQLAlchemy 2 ──► Postgres 17 (demo) / SQLite (tests)
MCP server (stdio) ── same services, signed caller context
```

| Folder | Contents |
|---|---|
| `backend/app/` | `api.py` (all routes), `services.py`, `security.py`, `models.py`, `db.py` (engine, `ensure_schema`), `seed.py`, `progress.py`, `profile.py`, `learning.py`, `library.py`, `reminders.py`, `reopened.py`, `org_sync.py`, `audit.py`, `clock.py`, `config.py`, `goal_types.py`, `mcp_server.py`, `mcp_context.py` |
| `backend/app/ai/` | `provider.py`, `self_appraisal.py`, `coach.py`, `guide.py`, `nudge.py`, `guards.py`, `tracing.py` |
| `backend/app/jira_adapter/` | interface, mock adapter, cloud stub, mapping to allowlisted snapshots |
| `backend/data/` | `mock_jira/conn_issues.json`, `learning/*.md`, `hr_docs/*.md` |
| `backend/tests/` | API, security, access-control, learning, reminders, reopened, org sync and offline eval-harness tests |
| `frontend/src/` | `App.tsx` (shell, menu, routing), `employee.tsx`, `learning.tsx`, `reminders.tsx`, `hr.tsx`, `orgsync.tsx`, `exec.tsx`, `profile.tsx`, `charts.tsx`, `ui.tsx`, `api.ts`, `styles.css` |
| `evals/` | golden cases, checks, rubric, runner, replayed answers, results, reports |
| `scripts/` | `run_evals.ps1`, `setup_local_postgres.ps1/.sql`, `mockups/shoot.mjs` |
| `tools/pg_mcp/` | least-privilege Postgres MCP server for developers |
| `docs/` | this handbook, AI inventory, eval report, productivity template, screens, sample org files |

- **Frontend conventions:** CSS class prefixes per area (`lg-` learning, `rm-` reminders, `ro-` reopened, `os-` org sync). The dev server proxies `/api` to `127.0.0.1:8000`.
- **Clock:** `app/clock.py` uses `BEONTRACK_TODAY` so dates are stable for the demo and evals.
- **Schema changes on the live demo database:** `db.ensure_schema()` adds missing columns to an existing Postgres database at start-up (no reset needed). New tables are created automatically.

## 10. Data model

18 tables: `departments`, `users`, `review_cycles`, `goals`, `goal_types`, `goal_progress`, `jira_issue_snapshots`, `goal_jira_links`, `jira_auto_link_skips`, `self_appraisals`, `self_appraisal_claims`, `manager_reviews`, `profile_requests`, `audit_logs`, `learning_plans`, `learning_quizzes`, `learning_cards`, `learning_practice`, `reminders`.

| Table | Key points |
|---|---|
| `users` | username (also the org-import `employee_id`), name, department, manager, Jira account, title, team, location, start date, phone, photo, `is_hr`, `is_executive`, `is_active` (soft delete) |
| `goals` | owner, category (goal type), title, success criteria, weight, status (`draft`, `pending_approval`, `active`, `at_risk`, `completed`, `closed`), metric label/unit/baseline/target/current |
| `goal_progress` | history of actual values |
| `jira_issue_snapshots` | allowlisted fields only, fetch time, `flagged_reason` for instruction-like text |
| `goal_jira_links` | goal, issue, contribution role and note, `linked_as_done` |
| `jira_auto_link_skips` | issues an employee removed, so automatic linking leaves them alone |
| `self_appraisals`, `self_appraisal_claims` | draft and submitted text; claims with citations or unverified label |
| `manager_reviews` | manager feedback, status (`draft`, `clarification_requested`, `submitted`), acknowledgement; a `rating` column for a manager-entered rating that the app does not yet fill |
| `learning_*` | plans (weekly steps), quizzes (questions, answers, score), cards (cards with new/knew/review), practice (task, attempt, feedback); all owner-only, removed with a draft goal |
| `reminders` | sender, recipient, topic, message, facts, status, day (one per person and topic per day) |
| `audit_logs` | who, action, target, details, time |

**Demo data in Docker:** the backend's database is a SQLite file in the `appdata` volume (`/data/beontrack.db`). On first start the container copies the team's snapshot (`backend/demo-data/beontrack-demo.db`) there; after that the volume keeps the changes. `docker compose down -v` deletes it, so the next start copies the snapshot again.

## 11. API reference

All routes are under `/api`. Every change needs the session cookie and the `x-csrf-token` header.

| Area | Routes |
|---|---|
| Health and sign-in | `GET /health` · `POST /auth/demo-login` · `POST /auth/logout` · `GET /users/me` · `GET /users/me/activity` · `GET /cycles/current` |
| Profile | `GET /profile` · `POST /profile/requests` · `DELETE /profile/requests/{id}` · `GET /hr/profile-requests` · `POST /hr/profile-requests/{id}/decision` |
| Goals and progress | `GET /goal-types` · `GET /goals` · `POST /goals` · `DELETE /goals/{id}` (draft only) · `POST /goals/{id}/agree` · `GET/POST /goals/{id}/progress` · `PUT /goals/{id}/target` · `GET /manager/reports/{user_id}/goals` |
| Evidence and Jira | `GET /goals/{id}/evidence` (linked Jira issues) · `GET /jira/links` · `POST /jira/issues/search` · `POST /goals/{id}/jira-links` · `DELETE /goal-jira-links/{id}` · `GET /jira/reopened?refresh=` |
| Appraisal and review | `POST /appraisals/draft` · `GET /appraisals/mine` · `GET /appraisals/{id}` · `POST /appraisals/{id}/submit` · `POST /appraisals/{id}/acknowledge` · `GET /manager/reviewees` · `POST /ai/manager-brief/{id}` · `POST /reviews/{id}` |
| Coach | `GET /coach` · `POST /coach/refresh` |
| HR | `GET /hr/cycle-dashboard` · `GET /hr/cycle-dashboard/teams/{department_id}` · `GET /hr/org` · `POST /hr/people` · `DELETE /hr/people/{id}` · `POST /hr/people/{id}/manager` · `GET /hr/people/{id}/record` · `GET /hr/documents` · `GET /hr/documents/search?q=` · `POST /hr/documents/ask` · `GET /hr/documents/{slug}` · `GET /hr/org/export` · `POST /hr/org/import/preview` · `POST /hr/org/import/apply` |
| Executive | `GET /exec/overview` |
| Learning guide | `GET /learning` · `GET /learning/library/{slug}` · `POST /learning/goals/{id}/plan` · `PUT /learning/plans/{id}/steps/{week}` · `POST /learning/ask` · `POST /learning/quiz` · `POST /learning/quiz/{id}/answers` · `POST /learning/notes` · `POST /learning/flashcards` · `GET /learning/goals/{id}/flashcards` · `PUT /learning/flashcards/{id}/cards/{index}` · `POST /learning/practice` · `GET /learning/goals/{id}/practice` · `POST /learning/practice/{id}/attempt` · `GET /learning/goals/{id}/weak-areas` |
| Reminders | `GET /reminders` · `GET /reminders/unread` · `GET /reminders/recipients` · `POST /reminders/draft` · `POST /reminders` · `POST /reminders/{id}/status` · `GET /reminders/suggestions` · `GET /reminders/summary` |

76 routes in total (`backend/app/api.py`).

## 12. Running, testing and operating

### 12.1 Prerequisites
- Python 3.12 and Node.js LTS (both installed on the build laptop; the venv is `backend\.venv`).
- SQLite by default (a file; Docker keeps it in the `appdata` volume), or Postgres 17 on a local server (port 5432).
- Docker Desktop only for the one-command Compose start (not installed on the build laptop).

### 12.2 Configuration (`.env` at the repo root; copy from `.env.example`; never commit it)

| Variable | Default | Purpose |
|---|---|---|
| `SESSION_SECRET` | none (required) | Signs session cookies and MCP contexts; 32+ random characters (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `DATABASE_URL` | `sqlite:///./beontrack.db` | Docker sets `sqlite:////data/beontrack.db`. Postgres: `postgresql+psycopg://beontrack:<password>@localhost:5432/beontrack` (written by `setup_local_postgres.ps1`) |
| `DEMO_MODE` | `false` | `true` enables password-less demo sign-in |
| `BEONTRACK_TODAY` | `2026-12-21` | Fixed app date |
| `MODEL_PROVIDER` | `claude` | `claude`, `ollama` or `fake` (offline stand-in; use it when no API key is set) |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Claude model ID |
| `CLAUDE_EFFORT` | `medium` | `low`, `medium`, `high`, `xhigh`, `max` |
| `OLLAMA_URL`, `OLLAMA_MODEL` | `http://localhost:11434`, `llama3.1:8b` | Local model; `MODEL_PROVIDER=ollama` alone switches to it (not used for the hackathon) |
| `JIRA_MODE` | `mock` | `mock` (synthetic CONN and HR projects) or `cloud` (stub) |
| `HR_SEARCH_SKILL_FILE` | the HR search skill | Path to the HR documents search skill (`backend/data/skills/hr-doc-search/SKILL.md`) |
| `APPRAISAL_AGENT` | `true` | Draft the self-appraisal with the tool-calling agent (falls back to the single-call draft) |
| `AUTO_LINK` | `true` | Link Jira issues to goals automatically on refresh, using the skill file; the employee can edit or remove each link |
| `COOKIE_SECURE` | `false` | `true` behind HTTPS |
| `BEONTRACK_ALLOWED_HOSTS` | empty | Extra host names the dev frontend answers to |
| `AI_TRACE` | on | `off` disables the AI call log |
| `ANTHROPIC_API_KEY` | not in `.env` | **Environment variable only**; see [section 13](#13-switching-to-the-real-claude-model-new-api-key) |

### 12.3 Start the app (local, no Docker)
```powershell
cd E:\BeOnTrack\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```
```powershell
cd E:\BeOnTrack\frontend
npm run dev
```
- Open http://localhost:5173 (or `http://<computer-name>:5173`; other computers need the firewall rule in the README).
- In Claude Code's desktop app the same two servers are the "backend" and "frontend" configurations in `.claude/launch.json`. The backend runs **without `--reload`**: restart it after any backend change.
- **Fresh install:** `python -m venv .venv`, `.\.venv\Scripts\pip install -r requirements.txt`, then `npm install` in `frontend`.
- **Team demo data:** stop the backend, then copy `backend/demo-data/beontrack-demo.db` to `backend/beontrack.db` (see `backend/demo-data/README.md`).
- **Reset the demo data:** stop the backend, then `.\.venv\Scripts\python.exe -m app.seed --reset`. This wipes everything and reseeds the larger original demo; use it only when you mean to.
- **Docker alternative:** `docker compose up --build` and open http://localhost:8080. A new `appdata` volume gets a copy of the team snapshot; `docker compose down -v` deletes it, so the next `up` copies it again.

### 12.4 Evals
- **Free offline run (what the report uses):** `.\scripts\run_evals.ps1`: pytest, then every golden case through the app's real code with recorded answers (`--provider replay`).
- **92 golden cases** (`evals/golden_cases.json`, listed in `evals/CASES.md`): 77 automated (57 run on the model, 20 code, security and access-control cases); the other 15 are manual design checks. AP-78 to AP-94 (22 December 2026) cover the self-appraisal agent, HR documents search (answers and keywords), goal suggestion and automatic linking, and goal planning.
- **Grading:** `evals/checks.py` (programmatic) plus a predefined 0–2 rubric with six dimensions (`evals/rubric.json`). A case passes only if it passes every check and the rubric (no 0, at least 75%).
- **Latest report:** `docs/EVAL_REPORT.md`, replay run v4 (21 December 2026): 41/41 model cases, 174/174 checks, rubric average 99.6%, 21/21 code cases. v4 added the Jira work-description cases AP-72 to AP-77.
- **When a prompt changes:** `python evals/run_evals.py --export-prompts`, record new answers blind in a Claude Code session into `evals/replays/claude-code/answers` (stamped in `MANIFEST.json` by system and input SHA; the replay refuses stale answers), replay, rubric-score blind, then `python evals/make_report.py`.
- **Live runs** (`.\scripts\run_evals.ps1 -Provider claude`) call the API and cost money; run them only once the new key is approved for that use (see [section 13](#13-switching-to-the-real-claude-model-new-api-key)).
- **Not yet covered by golden cases:** study notes, flashcards, practice feedback, next steps and search keywords, and the HR documents answer and search keywords (`hr_docs_answer`, `hr_docs_search`) (unit tests only, `tests/test_hr_docs.py`).

### 12.5 Tests
```powershell
cd E:\BeOnTrack\backend
.\.venv\Scripts\python.exe -m pytest -q
```
- 219 tests (22 December 2026), all passing. Tests use a temporary SQLite database, so they never touch the demo Postgres data. SQLite does not enforce foreign keys; tests that depend on cascades check the rows directly.
- Frontend: `npx tsc --noEmit` and `npm run build` in `frontend`.
- CI: `.github/workflows/evals.yml` runs pytest on every push; a live eval runs only if a repository secret is set.

### 12.6 Screenshots and mockups
- Run `shoot.mjs` against a **throwaway database**, never the demo one: it drafts a self-appraisal and AI answers. Seed one with `DATABASE_URL=sqlite:///E:/BeOnTrack/backend/shots.db python -m app.seed --reset` (from `backend`), start the **backend-shots** server from `.claude/launch.json` instead of **backend**, run `node scripts/mockups/shoot.mjs docs/screens`, then start **backend** again. Screens retaken on 22 December 2026 (29 shots).
```powershell
cd E:\BeOnTrack
node scripts/mockups/shoot.mjs docs/screens
```
- Needs both servers running with the demo data. Uses the installed Chrome or Edge in headless mode with a throwaway profile; nothing to install.
- Signs in as each demo user, opens every screen, creates a temporary learning goal for the Learning guide shots and removes it (with its plans, cards, quizzes and practice) at the end. Writes 31 PNGs and `index.json` (file names and captions).

### 12.7 Demo-day checklist
1. `pytest` green; `npm run build` green.
2. Backend and frontend running; `GET /api/health` shows the expected `model_provider`.
3. Sign in as each demo user once; Home shows the CONN-115 reopened notice for Employee and Manager.
4. If something was changed during rehearsal, reset or restore the demo data (CONN-115 must be linked and reopened).
5. Keep `DEMO_MODE=true` only on a trusted network; remove any firewall rule afterwards.

### Synthetic HR Jira project (added 21 December 2026)
- The mock Jira fixture (`backend/data/mock_jira/conn_issues.json`) also holds an **HR** project: **HR-1 to HR-12**, fictional HR team tasks (cycle announcement, goal-setting guidelines, check-in and self-appraisal reminders, onboarding checklist, calibration planning, an org-import bug, the data and AI notice review, manager training, profile request backlog, leavers, FY 2026 documents).
- Assigned to Prerna Demo (`acc-hr-prerna`) and Mehak Demo (`acc-hr-mehak`), each commenting on the other's issues, with dates in Q4 2026 and some work logged, so HR people see their own work on Jira evidence.
- Regenerate with `backend\.venv\Scripts\python.exe scripts\add_hr_jira_issues.py` (replaces the HR issues, never duplicates them). Synthetic data only.
- **Employee and manager issues (CONN-222 to CONN-242):** `backend\.venv\Scripts\python.exe scripts\add_employee_manager_jira.py` adds 21 synthetic issues for Amit (`acc-employee`) and Anshul (`acc-manager`): 5 both worked on (CONN-222 to CONN-226: the employee delivers, the manager reviews and comments), 8 only the employee worked on (CONN-227 to CONN-234, no manager input) and 8 only the manager worked on (CONN-235 to CONN-242: sprint planning, roadmap review, 1:1s, interview panel, go/no-go, escalation call, budget planning, retrospective). Re-running replaces them, never duplicates.

### Automatic linking and AI suggestions (Jira evidence screen)
- **Jira only:** evidence comes from Jira. Non-Jira contributions (mentoring, talks and similar), the "Other evidence" card, and logging Learning guide steps as evidence were removed on 21 December 2026, together with their table and data. A finished learning goal with no Jira work therefore shows as "unverified".
- **Automatic linking:** every time Jira evidence is refreshed (opening the screen, **Refresh**, or the one-minute re-check), each issue that is not linked yet and is not flagged is linked to one of the employee's open goals, in one model call, using the skill file. The link starts with the role taken from how the employee worked on the issue and a weightage of 10%. Issues the model says fit no goal stay unlinked ("Needs a goal"). Set `AUTO_LINK=false` to turn this off.
- **Status column without goals:** an issue that could not be linked (for example because you have no agreed goal yet) shows **Suggested · <goal type>**, chosen by the same skill file (a batch call, once per issue and skill version, kept in memory only). Hover for the reason. As soon as a goal is agreed, the issue links itself on the next refresh; if nothing fits it says **Needs a goal**. Weightage you free up is not refilled automatically.
- **The employee stays in control:** click any issue to open its popup and change the goal type, goal, role or note, then **Save changes**, or **Remove link**. Editing marks the link as reviewed. An issue the employee removes is never auto-linked again; they can still link it by hand from its popup. Auto-links are tagged "auto" in the table and show the AI's reason in the popup.
- **No weightage on a link:** linking an issue asks only for the goal and your role (and an optional note). The goal itself carries the weightage (set with the manager). There is no per-issue weightage and no 80% limit any more.
- **Effort taken (High / Medium / Low):** every linked issue shows how much effort you put into it, as one word: **High**, **Medium** or **Low**. There is no number, no hours and no score on any screen. It is worked out by the effort skill ([backend/data/skills/effort/SKILL.md](../backend/data/skills/effort/SKILL.md), applied in `backend/app/effort.py`): your Jira work logs if the issue has any; otherwise your first and last comment on the issue (a code fix, a config fix, a check, or "need more info"); no time counts while an issue waits for information, and counting restarts with the work after a colleague's reply; status history and pull requests correct the estimate. Under 2 hours is Low, 2 to under 6 is Medium, 6 or more is High. Hover for what it was based on. It is shown in the Issues table, the popup, My goals, the Self-appraisal tree and the manager's approvals, and it is not a weightage. The mock Jira has random dummy comments, history, pull requests and work logs (`scripts/add_dummy_jira_*.py`).
- **✦ AI suggestions** in the popup proposes up to three goals with a confidence and a reason; **Use this** only fills the form until the employee saves.
- **Teaching the AI:** edit `backend/data/skills/goal-linking/SKILL.md` (type definitions, signal words, worked examples, hard rules). It is read on every request and re-read when the file changes, so no restart is needed. Override the path with `GOAL_SKILL_FILE`. A changed skill file changes the prompt version hash in the trace log, so re-record any evals for these flows (`goal_assign`, `goal_suggest`).
- **Safeguards:** only the employee's own open goals can be chosen; the issue must be visible to them in Jira; issues flagged for instruction-like text are never sent or linked; only allowlisted issue fields go to the model; at most 25 issues per model call (the rest on the next refresh); if the model is unavailable or its output fails twice, fixed keyword rules answer. Endpoints: `POST /api/jira/issues/search` (links on refresh), `POST /api/jira/issues/{key}/suggest-goal`, `PATCH /api/goal-jira-links/{id}`.

### Manager approval of linked Jira issues
- **Nothing goes to the manager automatically.** A link (made by you or by the app) starts as **Not sent**. On Jira evidence, tick the issues (there is a select-all box in the header) and press **Send for approval (N)**: they become **Pending** for your manager. Issues the manager asked to change can be ticked and sent again. Changing the goal or role of a link puts it back to Not sent. (`POST /api/goal-jira-links/submit`, `link_ids` optional.)
- Once sent, the employee's direct manager opens **Jira approvals** (menu, with a badge of what is waiting). The tree goes employee → goal type → goal → issues (everything starts closed); each issue shows the employee's role and note, their description, the effort taken (High, Medium or Low) and the status. **Approve**, **Request changes** (comment required), or **Reject** (reason required) when the issue does not belong to that goal. A rejected link shows as **Rejected** with the reason on the employee's screens and in a Home reminder; it is not evidence (left out of the self-appraisal and its draft) and cannot be sent again as it is. The employee removes it or moves it to another goal, which makes it Not sent again.
- Only the direct manager can act, and flagged issues cannot be approved. The manager approves or asks for changes (with a comment); there is no re-rating of a link.
- If the employee later changes a link's goal or role, it goes back to Pending (a note-only edit keeps the approval). Auto-links stay Not sent until you send them.
- **On the employee's side:** the Manager status column on Jira evidence, the chip and the effort level on My goals and Self-appraisal, "N approved by your manager" on Home, and a Home reminder when changes were requested. Endpoints: `GET /api/manager/jira-links`, `POST /api/manager/jira-links/{id}/review`. Columns on `goal_jira_links`: `approval_status`, `employee_weightage`, `manager_comment`, `approved_by`, `approved_at`.
- Approval does not block submitting the self-appraisal; it shows the manager's view of the evidence.

### Reorganising the local database
`python -m app.reorg` shows the plan; `python -m app.reorg --apply [--tag NAME]` does it. It (1) copies every table into `bak_<tag>_<table>` (the tag defaults to today's date, e.g. `bak_20261221_users`) and, for SQLite, copies the database file to `beontrack.before-reorg-<tag>.db`; (2) empties people, goals, Jira links, appraisals, reviews, reminders, audit log, learning data and profile requests, keeping goal types, the review cycle and the Jira snapshots (CONN); (3) creates the four people above. Goals, links and appraisals start empty, so the employees add goals, the manager agrees them, and Jira issues then link to them as usual. To restore the old data, copy the backup tables back over the live ones (or restore the `.db` copy). Stop the backend first.

## 13. Switching to the real Claude model (new API key)

The app first ran on the offline stand-in (`MODEL_PROVIDER=fake`) because the team chose no API billing. On 22 December 2026 the demo setup was switched to `MODEL_PROVIDER=claude`; it calls Claude once `ANTHROPIC_API_KEY` is set on the computer that runs the backend. `.env.example` still says `fake`, so a new copy stays offline until someone sets both.

**Before you start:**
- Confirm the key is approved for this hackathon use and that only synthetic data will be sent (Alert Enterprise policy; check with the organizers or IT).
- Never paste the key into chat, code, `.env`, commit messages or screenshots.

**Steps (Windows):**
1. Store the key as your user environment variable. This prompts without showing it:
   ```powershell
   $k = Read-Host "Claude API key" -AsSecureString; [Environment]::SetEnvironmentVariable("ANTHROPIC_API_KEY", [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($k)), "User")
   ```
   Restarting the backend is enough: on Windows the app also reads the key from your user settings, so a server started before you set it (for example by Claude Code's desktop app) still finds it. Other programs, such as a terminal you run `python` in, need to be reopened.
2. In `.env` set `MODEL_PROVIDER=claude`. Keep `CLAUDE_MODEL=claude-opus-5-5` and `CLAUDE_EFFORT=medium` unless you decide otherwise.
3. Restart the backend. `GET http://localhost:8000/api/health` should show `"model_provider":"claude"`.
4. Try one flow (for example Self-appraisal → Draft with AI). If it fails, the app returns 503 with the reason: missing or invalid credentials, rate limit, or API unreachable (company proxy or firewall).
5. Optional, costs money: a live eval run, `.\scripts\run_evals.ps1 -Provider claude`, then compare with the replay report.

**How the code calls Claude** (`backend/app/ai/provider.py`, `ClaudeProvider`):
- Official Anthropic Python SDK (`anthropic` 2.23 installed; `requirements.txt` asks for ≥ 0.70); `anthropic.Anthropic()` reads `ANTHROPIC_API_KEY` from the environment.
- `client.beta.messages.create` with `model=CLAUDE_MODEL`, `max_tokens=16000`, `output_config={"effort": …, "format": {"type": "json_schema", "schema": …}}` (structured JSON output).
- Server-side refusal fallback is on: `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`. If Claude declines on safety grounds, the API retries on a fallback model; `fallback_used` is logged. Remove both arguments to turn it off.
- `stop_reason == "refusal"` raises `ModelRefused`; rate-limit, auth, status and connection errors become `ModelUnavailable` (503 in the API). So does having no key or sign-in at all (the SDK raises `TypeError` before sending anything): pages fall back to their fixed rules and AI buttons say the credentials are missing.
- Each call logs model, stop reason, request ID, token usage (including cache reads) and whether a fallback was used.

**Cost control:** every AI button press is at least one call (a second only if the first answer fails validation). Learning plans, flashcards and practice tasks are saved per goal, so reopening them costs nothing. Watch `backend/logs/ai_calls.jsonl` for token counts.

**To switch back:** set `MODEL_PROVIDER=fake` and restart the backend.

## 14. Moving the project to a new machine or Claude environment

1. **Get the code:** `git clone https://github.com/hardysaini-spec/BeOnTrack.git` (private; sign in with your GitHub account or a personal access token typed into Git Credential Manager yourself).
2. **Backend:** `cd BeOnTrack\backend`, `python -m venv .venv`, `.\.venv\Scripts\pip install -r requirements.txt`.
3. **Frontend:** `cd ..\frontend`, `npm install`.
4. **Configuration:** copy `.env.example` to `.env` at the repo root; set `SESSION_SECRET` and `DEMO_MODE=true`. For Postgres run `scripts\setup_local_postgres.ps1` yourself (it prompts for passwords and writes `DATABASE_URL`); otherwise SQLite is used.
5. **Demo data:** `.\.venv\Scripts\python.exe -m app.seed --reset` (from `backend`). Or use the team's shared snapshot (the current 28-person organisation and its activity): copy `backend/demo-data/beontrack-demo.db` to `backend/beontrack.db` and point `DATABASE_URL` at it; see `backend/demo-data/README.md`.
6. **Claude key:** [section 13](#13-switching-to-the-real-claude-model-new-api-key).
7. **Claude Code:** open the repo folder. `CLAUDE.md` at the repo root loads automatically and points here. Claude Code's memory from the old environment does not move, so this handbook is the source of truth. Add the "backend" and "frontend" configurations to `.claude/launch.json` with the new paths.
8. **Check:** `pytest -q` (219 pass), `npm run build`, sign in as each demo user, and re-take screenshots if needed.

## 15. Change log

| Date | Commit | Change |
|---|---|---|
| 20 Dec 2026 | `15295ea` | Hackathon build: app, evals, security note, docs |
| 20 Dec 2026 | `0318d71` | Learning guide and Reminders with AI help; evals v3 (70 cases) |
| 20 Dec 2026 | `66ed6d0` | Sidebar: only the menu scrolls, Sign out always visible |
| 21 Dec 2026 | `ad3873a` | Reopened-Jira notice; HR organisation CSV import/export |
| 21 Dec 2026 | `f16d1f9`, `58566f6` | Reopened notice clears live for both people and names who unlinked |
| 21 Dec 2026 | `4c30da9` | Learning guide tools: study notes, flashcards, practice, weak areas, smarter search, sources; Postgres deadlock fix in the reopened check |
| 21 Dec 2026 | `609f34c` | Dev frontend reachable by hostname; API stays private |
| 21 Dec 2026 | (next commit) | Self-appraisal in one section: AI-drafted, employee-edited 1–2 line description per linked Jira issue, and the draft built from them (one button, submit includes your latest edits); follow-up questions removed; 6 golden cases (AP-72 to AP-77) |
| 22 Dec 2026 | (uncommitted) | Self-appraisal agent: plan, read-only tool calls, observations, tool-error recovery, step limit, fallback, draft only; steps shown on screen |
| 21 Dec 2026 | (uncommitted) | Executives (Kaval Demo) get a view-only Organisation (Web and Chart, structure only); only HR can change it |
| 21 Dec 2026 | (uncommitted) | Organisation chart view redrawn as a top-down reporting tree; synthetic HR Jira project HR-1 to HR-12 (`scripts/add_hr_jira_issues.py`) for Prerna Demo (`acc-hr-prerna`) and Mehak Demo (`acc-hr-mehak`) |
| 21 Dec 2026 | (uncommitted) | HR cycle dashboard: counts for every team, Acknowledged column removed, click a team for its progress tree. Company view: Kaval Demo is Chief Financial Officer; Goals with evidence removed; clickable cycle steps list the managers behind on each; HR-style team table with a managers-only tree; small teams no longer hidden, so AP-21 became a manual case |
| 21 Dec 2026 | (uncommitted) | HR people update their own profile directly (no approval step; still recorded and audit-logged) |
| 21 Dec 2026 | (uncommitted) | HR documents: section search and an AI answer from the documents only, with checked citations (RAG); Kaval Demo management sign-in; larger demo organisation with a separate chart for Kaval's team; web chart rings adapt to any depth |
| 21 Dec 2026 | `2f193b1` | Phone layout; removing a draft goal also removes its Learning guide material (it used to fail on Postgres); screenshot script and 31 screenshots; this handbook, `CLAUDE.md`, blueprint and mockups v2.4; corrected eval figures in README, AI inventory and CASES.md |

## 16. Pending items and known gaps

Status on 21 December 2026, measured against the event brief's scoring matrix (brief pages 11–13), the blueprint v2.4 scope (sections 10, 13 and 16) and the mockups. **The score estimates are the developer's reading of the matrix, not an official score.** Judges score each criterion 1–5; points = score ÷ 5 × weight.

### 16.1 Score by criterion

| Criterion (weight) | Estimate | What is missing for a 5 ("Excellent") |
|---|---|---|
| Productivity impact (20) | 5 → 20 | `docs/PRODUCTIVITY.md` (22 December 2026): named users Adheesh Patariya and Pankaj Bharti with their statements; time saved **measured** on timed runs (about 18–22 hours a year per employee, plus 3 hours per direct report for managers). Show the before/after numbers in the demo's Problem segment |
| Context and prompting (10) | 4 → 8 | Show it stays sharp on long inputs (for example a goal with many linked issues) |
| Skills and MCP (15) | 4 → 12 | Both exist (Skill, MCP server, least-privilege Postgres MCP); show them working in the demo |
| Agent design (10) | 5 → 10 | Self-appraisal agent (22 December 2026): plan → call read-only tools → observe, tool errors handled and recovered from, a step limit, a fallback, and it saves a draft only; the steps are shown on screen. Show it in the demo |
| Grounding and RAG (10) | 4 → 8 | "Says it doesn't know when retrieval misses": Ask the guide labels general knowledge but never says plainly "this is not in the library" |
| Evals and tracing (15) | 4 → 12 | An LLM-judge run (`evals/judge.py` exists, unused), a live run on the real model, golden cases for the 21 December Learning guide tools |
| Security and guardrails (15) | 5 → 15 | Met: planted injection blocked, output filter, five entry points covered |
| Deployment and handover (5) | 3 → 3 | Docker one-command start tested by a teammate (21 December 2026); owner named in the AI inventory card (HR Department) |
| Bonus (+5) | 0 | Claude API and a local model switchable by configuration. Not claimed (team decision, 19 December 2026) |
| **Total** | **≈ 76 / 100** | |

**Gate risk:** the brief requires an app on the Claude API or a local model. The demo setup was switched to `MODEL_PROVIDER=claude` on 22 December 2026; it is met once the hackathon key is set on the demo computer ([section 13](#13-switching-to-the-real-claude-model-new-api-key)).

### 16.2 Must do before the demo (16:00, 22 December 2026)

| # | Item | Criterion | Suggested role |
|---|---|---|---|
| 1 | Switch to the real Claude model with the hackathon key; smoke-test every AI flow live (the stand-in's answers are simple, so check the real output) | Gate; all AI criteria | Context and Evals |
| 2 | ~~Named user and statement; before/after times for linking evidence, writing the self-appraisal and the manager review (`docs/PRODUCTIVITY.md`)~~ **Done with measured runs** (22 December 2026) | Productivity (20); demo "Problem" segment | Product and Safety |
| 3 | ~~Name the owner in `docs/AI_INVENTORY.md`~~ **Done**: HR Department (22 December 2026) | Deployment; demo "Next" segment | Product and Safety |
| 4 | ~~Test `docker compose up --build` on a laptop with Docker~~ **Done** (tested by a teammate, 21 December 2026) | Deployment | Builder |
| 5 | Live eval with the real model and the LLM judge; golden cases for study notes, flashcards, practice feedback, next steps and search keywords | Evals (15) | Context and Evals |
| 6 | Rehearse the demo against blueprint section 16; restore CONN-115 (linked and reopened) before the run | Demo | Everyone |
| 7 | Confirm with the organizers: the private personal GitHub repo, evals based on answers recorded in Claude Code, the code-freeze time | Gates | Product and Safety |

### 16.3 Points to gain if time allows

| Item | Criterion | Suggested role |
|---|---|---|
| ~~Agent loop for the self-appraisal~~ **Done** (22 December 2026): `appraisal_agent.py` | Agent design (10) | Builder |
| Ask the guide: answer "this is not in the learning library" when retrieval misses, instead of only labelling general knowledge | Grounding (10) | Context and Evals |
| Long-input check: a goal with many linked issues stays within limits and keeps citations right | Context (10) | Context and Evals |
| Show the MCP server and Skill working in the demo ("Under the hood") | Skills and MCP (15) | Builder |
| Optional: a tracing dashboard (the brief's kit suggests Langfuse or Arize Phoenix); today traces are a metadata-only JSON log | Evals and tracing | Context and Evals |

### 16.4 Gaps against the blueprint and mockups

| Item | Blueprint | Status |
|---|---|---|
| Quarterly / annual cycle selector | P0 | The annual cycle (FY-2026) is seeded, but there is **no selector** in the app |
| Manager review workspace | Mockup | Built: AI brief, feedback, Request clarification, Save draft, Submit. **Missing:** claims and sources side by side, manager observations, the **optional manager-entered rating** (no field) |
| Jira Evidence Mapper (AI) | Section 10 | Goal suggestions use fixed rules (keywords; Bugs and Stories → Customer Success); **no AI evidence summary** |
| AI goal drafting (AP-01 to AP-04) | Evals | Not built; those cases are checked by hand |
| Duplicate evidence (AP-08) | Evals | The same issue cannot be linked twice to the same goal (409); not automated as an eval |
| Annual summary consolidation, process-insight card, simple cycle template settings, manager team dashboard polish | P1 | Not built |
| Cycle template editor, rating-scale settings, exports other than the organisation CSV | Not in the 6-hour build | Not built (as planned) |
| Email reminders | Designed | Off |
| Phone layout, employee acknowledgement, department-level aggregates | P1 / if time | **Done** |

### 16.5 Other known gaps

- **Live model behaviour is not exercised by the replay evals** (structured-output enforcement, refusal fallback, rate limits, latency).
- **Org import "rejoin" rule** (removed in BeOnTrack but active in the HR file → comes back with their records) was chosen by the developer; the team owner has not confirmed it.
- **Jira comment authorship** for candidate discovery is matched in the adapter, because JQL has no comment-author field; this is unverified against real Jira Cloud.
- **Not an approved HR system:** a hackathon prototype. Legal, HR, security and data-protection review is needed before any real use (see "To confirm before any real use" in the security note).
