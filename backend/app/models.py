"""Data model (blueprint v2.2 section 8). PostgreSQL (schema and demo data: db/init/*.sql); SQLite only for the automated tests."""
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def _now() -> datetime:
    from .clock import now  # demo-aware clock (see clock.py)
    return now()


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    jira_account_id: Mapped[str | None] = mapped_column(String(80))
    title: Mapped[str | None] = mapped_column(String(120))      # job title
    team: Mapped[str | None] = mapped_column(String(80))        # team inside the department, e.g. Dev or QA
    location: Mapped[str | None] = mapped_column(String(80))
    start_date: Mapped[date | None] = mapped_column(Date)
    phone: Mapped[str | None] = mapped_column(String(30))       # work phone
    photo: Mapped[str | None] = mapped_column(Text)              # small data-URL image, set only through an approved request
    goal_role: Mapped[str | None] = mapped_column(String(40), nullable=True)  # the role the goal sheet is recommended for; only HR sets it (else it comes from the department)
    is_hr: Mapped[bool] = mapped_column(Boolean, default=False)
    is_executive: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class ReviewCycle(Base):
    __tablename__ = "review_cycles"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)  # e.g. Q4-2026, FY-2026
    cycle_type: Mapped[str] = mapped_column(String(10))  # QUARTERLY | ANNUAL
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    window_open: Mapped[date] = mapped_column(Date)
    window_close: Mapped[date] = mapped_column(Date)
    milestones: Mapped[list] = mapped_column(JSON, default=list)  # [{label, date, end?, kind}] set by HR


class ActiveCycleChoice(Base):
    """The review cycle HR chose for the app (see cycles.py). user_id NULL is the choice for everyone (Apply to all);
    a user_id is one HR person's own choice (Apply to self), which applies to them only and wins over the choice for everyone."""
    __tablename__ = "active_cycle_choices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), unique=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("review_cycles.id"))
    set_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    set_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Goal(Base):
    __tablename__ = "goals"
    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("review_cycles.id"))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(80))
    success_criteria: Mapped[str] = mapped_column(Text, default="")
    weight: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|pending_approval|active|at_risk|completed|closed
    version: Mapped[int] = mapped_column(Integer, default=1)
    # A proposed goal can be sent back by the manager with a recommended weightage and a reason; the employee reviews it and resubmits.
    awaiting: Mapped[str] = mapped_column(String(10), default="manager")  # who must act on a proposed goal: manager | employee
    recommended_weight: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manager_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # The manager's latest direct change to an agreed goal's weightage, shown to the employee until they acknowledge it.
    modified_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    modified_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    modified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    modified_ack: Mapped[bool] = mapped_column(Boolean, default=False)
    # Deleting a goal needs the other side's approval: the employee asks their manager, or the manager asks the employee.
    delete_requested_by: Mapped[int | None] = mapped_column(Integer, nullable=True)  # user id of the person who asked, while it is pending
    delete_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    delete_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delete_response: Mapped[str | None] = mapped_column(String(300), nullable=True)  # why the other side declined, shown to the asker
    # The employee's change to an AGREED goal waits here until the manager approves it (a goal nobody has agreed yet is edited directly).
    change_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    change_criteria: Mapped[str | None] = mapped_column(String(500), nullable=True)
    change_weight: Mapped[int | None] = mapped_column(Integer, nullable=True)
    change_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    change_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    change_response: Mapped[str | None] = mapped_column(String(300), nullable=True)  # why the manager declined, shown to the employee
    # Measurable target agreed with the manager. Progress % = (current - start) / (target - start), so "lower is better"
    # targets (start 120 min, target 60 min) work too. All empty = no measurable target; the goal shows evidence only.
    metric_label: Mapped[str | None] = mapped_column(String(80))      # what is measured, e.g. "Recurring incidents per month"
    metric_unit: Mapped[str | None] = mapped_column(String(12))       # short suffix shown after numbers, e.g. "%", "min"
    metric_start: Mapped[float | None] = mapped_column(Float)         # baseline when the goal was agreed
    metric_target: Mapped[float | None] = mapped_column(Float)
    metric_current: Mapped[float | None] = mapped_column(Float)       # latest actual value (copy of the newest GoalProgress)
    metric_updated_at: Mapped[datetime | None] = mapped_column(DateTime)


class GoalTypeRow(Base):
    """Master data: the goal types employees choose from. Seeded from goal_types.GOAL_TYPES; a goal's `category` holds `label`."""
    __tablename__ = "goal_types"
    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    label: Mapped[str] = mapped_column(String(80), unique=True)
    hint: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class GoalProgress(Base):
    """Every actual value the employee recorded, oldest first: the history behind a goal's progress %."""
    __tablename__ = "goal_progress"
    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id"))
    value: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(Text, default="")
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class JiraIssueSnapshot(Base):
    __tablename__ = "jira_issue_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_key: Mapped[str] = mapped_column(String(40), unique=True)
    project_key: Mapped[str] = mapped_column(String(20))
    fields: Mapped[dict] = mapped_column(JSON)  # allowlisted fields only
    flagged_reason: Mapped[str | None] = mapped_column(String(200))
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class MockJiraIssue(Base):
    """The synthetic CONN project as the mock Jira serves it, loaded by db/init/04_sample_jira.sql.

    Source of truth is backend/data/mock_jira/conn_issues.json; the SQL is generated from it (python -m app.dbscripts generate).
    The mock adapter reads this table and falls back to the JSON file when it is empty (tests, fresh SQLite).
    """
    __tablename__ = "mock_jira_issues"
    issue_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_key: Mapped[str] = mapped_column(String(20))
    position: Mapped[int] = mapped_column(Integer)  # keeps the fixture's order
    issue: Mapped[dict] = mapped_column(JSON)  # Jira Cloud REST v3 shape plus fixture-only _visible_to / _watchers


class GoalJiraLink(Base):
    __tablename__ = "goal_jira_links"
    __table_args__ = (UniqueConstraint("goal_id", "snapshot_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id"))
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("jira_issue_snapshots.id"))
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    contribution_roles: Mapped[list | None] = mapped_column(JSON, nullable=True)  # what the person did: development, qa_validation, implementation, db_changes, design_impl, pr_review, pr_merge, others (several allowed)
    contribution_role: Mapped[str] = mapped_column(String(20))  # owner|implementer|reviewer|investigator|coordinator|mentor
    contribution_note: Mapped[str] = mapped_column(Text, default="")
    auto_linked: Mapped[bool] = mapped_column(Boolean, default=False)  # created by the app from the skill file, not picked by the employee
    auto_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    weightage: Mapped[int | None] = mapped_column(Integer, nullable=True)  # no longer used: the read-only effort score replaced a per-issue weightage (column kept so older databases and backups still load)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    # Was the issue resolved when it was linked? If it was and Jira now shows it unresolved, it was reopened (see reopened.py).
    linked_as_done: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # The manager's decision on this link: pending | approved | changes_requested. On approval they may re-rate the weightage;
    # employee_weightage keeps what the employee proposed.
    approval_status: Mapped[str] = mapped_column(String(20), default="not_sent")  # not_sent | pending | approved | changes_requested
    employee_weightage: Mapped[int | None] = mapped_column(Integer, nullable=True)  # no longer used (see weightage above)
    manager_comment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 1-2 line description of the work for the self-appraisal: drafted by the AI (or fixed rules), then edited by the employee.
    work_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    work_summary_source: Mapped[str | None] = mapped_column(String(10), nullable=True)  # ai | rules | employee


class JiraAutoLinkSkip(Base):
    """Issues an employee removed from their goals: automatic linking leaves them alone from then on."""
    __tablename__ = "jira_auto_link_skips"
    __table_args__ = (UniqueConstraint("user_id", "issue_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    issue_key: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)



class SelfAppraisal(Base):
    __tablename__ = "self_appraisals"
    __table_args__ = (UniqueConstraint("cycle_id", "employee_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("review_cycles.id"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|submitted|reopened
    version: Mapped[int] = mapped_column(Integer, default=1)
    summary: Mapped[str] = mapped_column(Text, default="")
    questions: Mapped[list] = mapped_column(JSON, default=list)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)


class AppraisalClaim(Base):
    __tablename__ = "self_appraisal_claims"
    id: Mapped[int] = mapped_column(primary_key=True)
    appraisal_id: Mapped[int] = mapped_column(ForeignKey("self_appraisals.id"))
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id"))
    claim_text: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(30))  # jira_snapshot|employee_provided|manager_provided|ai_suggestion
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)
    label: Mapped[str] = mapped_column(String(20))  # verified | unverified


class ManagerReview(Base):
    __tablename__ = "manager_reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    appraisal_id: Mapped[int] = mapped_column(ForeignKey("self_appraisals.id"), unique=True)
    manager_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|clarification_requested|submitted
    feedback: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[str | None] = mapped_column(String(40))  # optional, human-entered only
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime)  # set when the employee acknowledges the final review


class ProfileRequest(Base):
    """An employee's request to change their own profile. Nothing changes until HR approves it."""
    __tablename__ = "profile_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | changed | rejected | withdrawn
    requested: Mapped[dict] = mapped_column(JSON)          # only the fields the employee changed
    previous: Mapped[dict] = mapped_column(JSON)           # those fields' values when the request was made
    applied: Mapped[dict | None] = mapped_column(JSON)     # what HR applied (differs from `requested` when HR changed it)
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LearningPlan(Base):
    """A learning plan for one of the user's own goals. Steps cite library sections, or are labelled general knowledge."""
    __tablename__ = "learning_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    goal_id: Mapped[int] = mapped_column(ForeignKey("goals.id"))
    topic: Mapped[str] = mapped_column(String(200))
    steps: Mapped[list] = mapped_column(JSON, default=list)   # [{week, title, activity, sources:[chunk ids], basis, done, evidence_id}]
    provider: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LearningQuiz(Base):
    """A short quiz from library sections. Answers stay on the server until the user submits."""
    __tablename__ = "learning_quizzes"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    topic: Mapped[str] = mapped_column(String(200))
    questions: Mapped[list] = mapped_column(JSON, default=list)  # [{q, options, answer_index, source}]
    answers: Mapped[list | None] = mapped_column(JSON)
    score: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Reminder(Base):
    """A reminder from one person to another (HR to anyone, manager to report, employee to own manager). In-app; email is off."""
    __tablename__ = "reminders"
    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    topic: Mapped[str] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text)
    drafted_by_ai: Mapped[bool] = mapped_column(Boolean, default=False)
    email_status: Mapped[str] = mapped_column(String(30), default="off")  # off | queued | sent | failed (email not built yet)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime)


class LearningCards(Base):
    """A flashcard set. Each card keeps the learner's own mark: new, knew or review."""
    __tablename__ = "learning_cards"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    topic: Mapped[str] = mapped_column(String(200))
    cards: Mapped[list] = mapped_column(JSON, default=list)  # [{front, back, source, status}]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LearningPractice(Base):
    """A practice task, the learner's latest attempt and the AI's learning feedback (never a score)."""
    __tablename__ = "learning_practice"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    goal_id: Mapped[int | None] = mapped_column(ForeignKey("goals.id"))
    topic: Mapped[str] = mapped_column(String(200))
    task: Mapped[dict] = mapped_column(JSON)
    attempt: Mapped[str | None] = mapped_column(Text)
    feedback: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class GoalPlan(Base):
    """A person's goal sheet: goal types with goals under them, each with a weightage. Separate from the older `goals` table and the screens
    that use it. Made by importing a sheet, by accepting an AI recommendation for their role, or by hand; one plan per person is active."""
    __tablename__ = "goal_plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(120), default="Goal sheet")
    source: Mapped[str] = mapped_column(String(200), default="manual")  # "sheet: <file name>" | "AI recommendation: <role>" | "manual"
    role: Mapped[str | None] = mapped_column(String(40), nullable=True)  # the role the recommendation was made for
    designation: Mapped[str | None] = mapped_column(String(120), nullable=True)  # read from an imported sheet, used to guess the role
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    reviewed_sig: Mapped[str | None] = mapped_column(String(40), nullable=True)   # fingerprint of the sheet the AI last reviewed and found fine (or that came from its advice)
    proposed_sig: Mapped[str | None] = mapped_column(String(40), nullable=True)   # fingerprint of the sheet the AI last proposed


class GoalPlanType(Base):
    __tablename__ = "goal_plan_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("goal_plans.id"))
    name: Mapped[str] = mapped_column(String(120))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


# (GoalPlan.reviewed_sig / proposed_sig: fingerprints of the sheet the AI last reviewed, so an unchanged sheet is not reviewed again)
class GoalPlanItem(Base):
    __tablename__ = "goal_plan_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("goal_plans.id"))
    type_id: Mapped[int] = mapped_column(ForeignKey("goal_plan_types.id"))
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    weightage: Mapped[float] = mapped_column(Float, default=0)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    goal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the goal this item feeds (Jira evidence, self-appraisal), see goal_plan.sync_goals


class GoalTemplate(Base):
    """HR's template for Goals and goal types (from an Excel file): goal type names and goal names only. HR applies it to people; the newest active one is used."""
    __tablename__ = "goal_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(160), default="")
    types: Mapped[list] = mapped_column(JSON, default=list)  # [{name, goals:[name]}]
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
