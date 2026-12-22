"""REST API (blueprint v2.2 section 9). All routes live under /api; identity comes from the session cookie."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, cycles, learning, org_sync, profile, progress, reminders, reopened, services, work_items
from .ai.provider import get_provider
from . import goal_plan, hr_export, jira_approval
from .config import settings
from .db import get_db
from .models import User
from .security import CSRF_COOKIE, SESSION_COOKIE, SESSION_MAX_AGE, Caller, current_caller, issue_session, visible_appraisal

router = APIRouter(prefix="/api")


@router.get("/health")
def health():
    return {"status": "ok", "demo_mode": settings().demo_mode, "model_provider": settings().model_provider, "jira_mode": settings().jira_mode}


# ---------------- auth ----------------

class DemoLogin(BaseModel):
    username: str = Field(max_length=80)


@router.post("/auth/demo-login")
def demo_login(body: DemoLogin, response: Response, db: Session = Depends(get_db)):
    if not settings().demo_mode:
        raise HTTPException(404, "Not found")
    user = db.scalar(select(User).where(User.username == body.username, User.is_active.is_(True)))
    if not user:
        raise HTTPException(404, "Unknown demo user")
    token, csrf = issue_session(user.id)
    secure = settings().cookie_secure
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", secure=secure, max_age=SESSION_MAX_AGE)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, samesite="lax", secure=secure, max_age=SESSION_MAX_AGE)
    audit.record(db, user.id, "auth.demo_login", "user", user.id)
    db.commit()
    return {"ok": True, "csrf": csrf}


@router.post("/auth/logout")
def logout(response: Response, caller: Caller = Depends(current_caller)):
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)
    return {"ok": True}


@router.get("/users/me")
def users_me(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.me(caller, db)


@router.get("/cycles/current")
def cycle_current(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    c = services.current_cycle(db, caller)
    return {"code": c.code, "start": c.start_date.isoformat(), "end": c.end_date.isoformat(),
            "window_open": c.window_open.isoformat(), "window_close": c.window_close.isoformat(), "today": settings().today.isoformat(),
            "milestones": c.milestones or [], **cycles.state(db, caller.id)}


class ProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=80)
    phone: str | None = Field(default=None, max_length=30)
    photo: str | None = Field(default=None, max_length=420_000)  # data URL; size and type are checked again in profile.py


@router.get("/profile")
def my_profile(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return profile.my_profile(db, caller)


@router.post("/profile/requests")
def profile_request(body: ProfileIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return profile.submit_request(db, caller, body.model_dump())


@router.delete("/profile/requests/{request_id}")
def profile_withdraw(request_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return profile.withdraw_request(db, caller, request_id)


@router.get("/hr/profile-requests")
def hr_profile_requests(status: str = "pending", caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return profile.hr_requests(db, caller, status)


class DecisionIn(BaseModel):
    action: str
    note: str | None = Field(default=None, max_length=500)
    values: ProfileIn | None = None


@router.post("/hr/profile-requests/{request_id}/decision")
def hr_profile_decision(request_id: int, body: DecisionIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return profile.hr_decide(db, caller, request_id, body.action, body.note, body.values.model_dump() if body.values else None)


@router.get("/users/me/activity")
def my_activity(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.my_activity(db, caller)


# ---------------- goals and evidence ----------------

class MetricIn(BaseModel):
    label: str = Field(default="", max_length=80)
    unit: str = Field(default="", max_length=12)
    start: float | None = None
    target: float | None = None


class GoalIn(BaseModel):
    title: str = Field(max_length=200)
    category: str = Field(max_length=80)          # one of the four goal types (GET /api/goal-types)
    success_criteria: str = Field(default="", max_length=2000)
    weight: int = 0
    metric: MetricIn | None = None


@router.get("/goal-types")
def goal_types(request: Request, db: Session = Depends(get_db)):
    """The goal types to show: the ones on the signed-in person's own goal sheet, else the company list (also for someone not signed in)."""
    try:
        caller = current_caller(request, db)
    except HTTPException:
        return services.goal_types(db)
    return goal_plan.sheet_types(db, caller.id) or services.goal_types(db)


@router.get("/goals")
def goals(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.list_my_goals(db, caller)


@router.post("/goals")
def create_goal(body: GoalIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.create_goal(db, caller, body.title, body.category, body.success_criteria, body.weight,
                                body.metric.model_dump() if body.metric else None)


@router.delete("/goals/{goal_id}")
def remove_draft_goal(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    services.remove_draft_goal(db, caller, goal_id)
    return {"removed": goal_id}


@router.post("/goals/{goal_id}/agree")
def agree_goal(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.agree_goal(db, caller, goal_id)


class ProgressIn(BaseModel):
    value: float
    note: str = Field(default="", max_length=280)


class TargetIn(BaseModel):
    label: str = Field(max_length=80)
    unit: str = Field(default="", max_length=12)
    start: float
    target: float


@router.get("/goals/{goal_id}/progress")
def goal_progress(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return progress.history(db, caller, goal_id)


@router.post("/goals/{goal_id}/progress")
def record_progress(goal_id: int, body: ProgressIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return progress.record(db, caller, goal_id, body.value, body.note)


class WeightageIn(BaseModel):
    weight: int = Field(ge=0, le=100)
    reason: str = Field(min_length=3, max_length=300)


@router.put("/goals/{goal_id}/weightage")
def modify_weightage(goal_id: int, body: WeightageIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.modify_weightage(db, caller, goal_id, body.weight, body.reason)


class GoalEditIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    success_criteria: str | None = Field(default=None, max_length=500)
    weight: int | None = Field(default=None, ge=0, le=100)
    reason: str | None = Field(default=None, max_length=300)


class ChangeDecisionIn(BaseModel):
    approve: bool
    comment: str | None = Field(default=None, max_length=300)


@router.put("/goals/{goal_id}")
def goal_edit(goal_id: int, body: GoalEditIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.edit_goal(db, caller, goal_id, body.title, body.success_criteria, body.weight, body.reason)


@router.post("/goals/{goal_id}/change-decision")
def goal_change_decision(goal_id: int, body: ChangeDecisionIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.decide_goal_change(db, caller, goal_id, body.approve, body.comment)


@router.post("/goals/{goal_id}/change-withdraw")
def goal_change_withdraw(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.withdraw_goal_change(db, caller, goal_id)


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/goals/{goal_id}/reject")
def goal_reject(goal_id: int, body: RejectIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.reject_goal(db, caller, goal_id, body.reason)


class DeleteAskIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class DeleteDecisionIn(BaseModel):
    approve: bool
    comment: str | None = Field(default=None, max_length=300)


@router.post("/goals/{goal_id}/delete-request")
def goal_delete_request(goal_id: int, body: DeleteAskIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.request_goal_deletion(db, caller, goal_id, body.reason)


@router.post("/goals/{goal_id}/delete-decision")
def goal_delete_decision(goal_id: int, body: DeleteDecisionIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.decide_goal_deletion(db, caller, goal_id, body.approve, body.comment)


@router.post("/goals/{goal_id}/delete-withdraw")
def goal_delete_withdraw(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.withdraw_goal_deletion(db, caller, goal_id)


# ---------------- the new goal sheet (goal types, goals, weightage; imported or recommended by role) ----------------

class PlanGoalIn(BaseModel):
    goal_id: int | None = None
    name: str = Field(max_length=160)
    description: str = Field(default="", max_length=2000)
    weightage: float = Field(default=0, ge=0, le=80)


class PlanTypeIn(BaseModel):
    name: str = Field(max_length=80)
    goals: list[PlanGoalIn] = Field(default_factory=list, max_length=25)


class PlanSaveIn(BaseModel):
    types: list[PlanTypeIn] = Field(max_length=12)
    title: str | None = Field(default=None, max_length=120)
    role: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=200)


class GoalRoleIn(BaseModel):
    role: str | None = Field(default=None, max_length=40)  # empty = back to the role taken from the department


class PlanImportIn(BaseModel):
    filename: str = Field(max_length=200)
    content_base64: str = Field(max_length=3_000_000)


@router.get("/goal-plan")
def plan_get(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return goal_plan.get_plan(db, caller)


@router.put("/goal-plan")
def plan_save(body: PlanSaveIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return goal_plan.save_plan(db, caller, [t.model_dump() for t in body.types], body.title, body.source)


@router.get("/hr/goal-template")
def hr_goal_template(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return goal_plan.get_template(db, caller)


@router.post("/hr/goal-template")
def hr_goal_template_upload(body: PlanImportIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """HR only: upload the template for Goals and goal types (an Excel file)."""
    return goal_plan.save_template(db, caller, body.filename, body.content_base64)


class ApplyAllIn(BaseModel):
    replace_existing: bool = False  # also replace people who already have a goal sheet


@router.post("/hr/goal-template/apply-all")
def hr_goal_template_apply_all(body: ApplyAllIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """HR only: give everyone the template's goal types and goals as their goal sheet."""
    return goal_plan.apply_template_to_all(db, caller, body.replace_existing, get_provider)


@router.post("/hr/people/{person_id}/goal-plan/apply-template")
def hr_goal_template_apply(person_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """HR only: give a person the template's goal types and goals as their goal sheet."""
    return goal_plan.apply_template(db, caller, person_id, get_provider)


@router.post("/goal-plan/submit")
def plan_submit(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """Sends the saved sheet to the manager for agreement."""
    return goal_plan.submit_plan(db, caller)


@router.post("/goal-plan/recommend")
def plan_recommend(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """Runs the AI in the backend on the sheet on file and returns what it would change (or that nothing needs to change). Nothing is saved."""
    return goal_plan.recommend(db, caller, get_provider)


@router.get("/hr/people/{person_id}/goal-role")
def hr_goal_role_get(person_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return goal_plan.person_role(db, caller, person_id)


@router.put("/hr/people/{person_id}/goal-role")
def hr_goal_role_set(person_id: int, body: GoalRoleIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return goal_plan.set_person_role(db, caller, person_id, body.role)


@router.get("/updates/stamp")
def updates_stamp(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"stamp": services.change_stamp(db, caller)}


@router.post("/goals/{goal_id}/change-seen")
def goal_change_seen(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.acknowledge_goal_change(db, caller, goal_id)


class ResubmitIn(BaseModel):
    weight: int | None = Field(default=None, ge=0, le=100)  # none: accept the manager's recommendation


@router.post("/goals/{goal_id}/resubmit")
def resubmit_goal(goal_id: int, body: ResubmitIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.resubmit_goal(db, caller, goal_id, body.weight)


@router.put("/goals/{goal_id}/target")
def set_target(goal_id: int, body: TargetIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return progress.set_target(db, caller, goal_id, body.label, body.unit, body.start, body.target)


@router.get("/manager/reports/{user_id}/goals")
def report_goals(user_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return progress.report_goals(db, caller, user_id)


@router.get("/goals/{goal_id}/evidence")
def evidence(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.goal_evidence(db, caller, goal_id)


# ---------------- Jira (through the adapter; mock by default) ----------------

class JqlIn(BaseModel):
    jql: str = Field(default="", max_length=1000)


@router.post("/jira/issues/search")
def jira_search(body: JqlIn | None = None, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.search_jira_candidates(db, caller, body.jql if body else None, get_provider)


@router.post("/jira/issues/{issue_key}/suggest-goal")
def jira_suggest_goal(issue_key: str = Path(pattern=r"^[A-Z][A-Z0-9]+-\d+$", max_length=40), caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.suggest_goal_for_issue(db, caller, issue_key, get_provider)


class LinkIn(BaseModel):
    issue_key: str = Field(max_length=40, pattern=r"^[A-Z][A-Z0-9]+-\d+$")
    contribution_role: str | None = None            # the older single role, still accepted
    contribution_roles: list[str] | None = Field(default=None, max_length=8)  # what you did: development, qa_validation, implementation, db_changes, design_impl, pr_review, pr_merge, others
    contribution_note: str = Field(default="", max_length=2000)


@router.post("/goals/{goal_id}/jira-links")
def jira_link(goal_id: int, body: LinkIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.link_jira_issue(db, caller, goal_id, body.issue_key, body.contribution_role, body.contribution_note, body.contribution_roles)


class ReviewLinkIn(BaseModel):
    decision: str
    comment: str | None = Field(default=None, max_length=500)


@router.get("/manager/jira-links")
def manager_jira_links(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return jira_approval.list_for_manager(db, caller)


@router.post("/manager/jira-links/{link_id}/review")
def manager_review_link(link_id: int, body: ReviewLinkIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return jira_approval.review(db, caller, link_id, body.decision, body.comment)



class SubmitLinksIn(BaseModel):
    link_ids: list[int] | None = Field(default=None, max_length=500)  # none: every link that is waiting to be sent


@router.post("/goal-jira-links/submit")
def submit_links(body: SubmitLinksIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.submit_links_for_approval(db, caller, body.link_ids)


class LinkEditIn(BaseModel):
    goal_id: int | None = None
    contribution_role: str | None = None
    contribution_roles: list[str] | None = Field(default=None, max_length=8)
    contribution_note: str = Field(default="", max_length=2000)


@router.patch("/goal-jira-links/{link_id}")
def jira_link_edit(link_id: int, body: LinkEditIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.update_jira_link(db, caller, link_id, body.goal_id, body.contribution_role, body.contribution_note, body.contribution_roles)


@router.delete("/goal-jira-links/{link_id}")
def jira_unlink(link_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    services.unlink_jira_issue(db, caller, link_id)
    return {"ok": True}


# ---------------- self-appraisal ----------------

class DescribeIn(BaseModel):
    link_ids: list[int] | None = Field(default=None, max_length=200)  # none: every issue without a description yet


class WorkDescriptionIn(BaseModel):
    description: str = Field(default="", max_length=2000)


@router.get("/appraisals/work-items")
def work_items_list(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return work_items.list_items(db, caller)


@router.post("/appraisals/work-items/describe")
def work_items_describe(body: DescribeIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return work_items.describe(db, caller, get_provider(), body.link_ids)


@router.put("/appraisals/work-items/{link_id}")
def work_items_save(link_id: int, body: WorkDescriptionIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return work_items.save(db, caller, link_id, body.description)


@router.post("/appraisals/draft")
def draft(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.draft_self_appraisal(db, caller, get_provider())


@router.get("/coach")
def coach(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.coach(db, caller, get_provider)


@router.post("/coach/refresh")
def coach_refresh(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.coach(db, caller, get_provider, refresh=True)


@router.get("/appraisals/mine")
def my_appraisal(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"appraisal": services.my_appraisal(db, caller)}


@router.get("/appraisals/{appraisal_id}")
def get_appraisal(appraisal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.appraisal_out(db, visible_appraisal(db, caller, appraisal_id))


@router.post("/appraisals/{appraisal_id}/submit")
def submit(appraisal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.submit_self_appraisal(db, caller, appraisal_id)


@router.post("/appraisals/{appraisal_id}/acknowledge")
def acknowledge(appraisal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.acknowledge_review(db, caller, appraisal_id)


# ---------------- manager ----------------

@router.get("/manager/reviewees")
def reviewees(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.manager_reviewees(db, caller)


class BriefIn(BaseModel):
    question: str | None = Field(default=None, max_length=2000)


@router.post("/ai/manager-brief/{appraisal_id}")
def brief(appraisal_id: int, body: BriefIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.manager_brief(db, caller, appraisal_id, body.question)


class ReviewIn(BaseModel):
    feedback: str = Field(max_length=4000)
    action: str = "save"
    rating: str | None = Field(default=None, max_length=40)


class RatingIn(BaseModel):
    rating: float
    feedback: str | None = Field(default=None, max_length=4000)  # optional details; left out = keep what is there


@router.post("/reviews/{appraisal_id}/rating")
def review_rating(appraisal_id: int, body: RatingIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.save_rating(db, caller, appraisal_id, body.rating, body.feedback)


@router.post("/reviews/{appraisal_id}")
def review(appraisal_id: int, body: ReviewIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.save_review(db, caller, appraisal_id, body.feedback, body.action, body.rating)


# ---------------- HR ----------------

@router.get("/hr/cycle-dashboard")
def hr(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_dashboard(db, caller)


@router.get("/hr/cycle-dashboard/teams/{department_id}")
def hr_team_progress(department_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_team_progress(db, caller, department_id)


@router.get("/hr/cycle-options")
def hr_cycle_options(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """The quarterly and yearly cycles HR can switch to, and which one is in effect for the caller and for everyone."""
    if not caller.user.is_hr:
        raise HTTPException(403, "HR only")
    return {**cycles.options(db), "current": cycles.state(db, caller.id)}


class CycleApplyIn(BaseModel):
    code: str = Field(max_length=20)
    scope: str = Field(pattern="^(self|all)$")  # self: only the HR person's own view; all: every login


@router.post("/hr/cycle/apply")
def hr_cycle_apply(body: CycleApplyIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return cycles.apply(db, caller.user, body.code, body.scope)


@router.get("/hr/org")
def hr_org(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_org(db, caller)


class PersonIn(BaseModel):
    name: str = Field(max_length=80)
    title: str = Field(max_length=120)
    manager_id: int
    department: str | None = Field(default=None, max_length=80)
    team: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=80)
    start_date: date | None = None


@router.post("/hr/people")
def hr_add_person(body: PersonIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_add_person(db, caller, body.name, body.title, body.manager_id, body.department, body.team, body.location, body.start_date)


@router.delete("/hr/people/{person_id}")
def hr_remove_person(person_id: int, new_manager_id: int | None = None, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_remove_person(db, caller, person_id, new_manager_id)


class MoveIn(BaseModel):
    manager_id: int


@router.post("/hr/people/{person_id}/manager")
def hr_move_person(person_id: int, body: MoveIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_move_person(db, caller, person_id, body.manager_id)


@router.get("/hr/people/{person_id}/record")
def hr_record(person_id: int, reason: str, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_record(db, caller, person_id, reason)


@router.get("/hr/people/{person_id}/record/download")
def hr_record_download(person_id: int, reason: str, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """HR only: the submitted self-appraisal with its goals, Jira evidence, approvals and the manager's review, as a downloadable HTML file."""
    name, html = hr_export.appraisal_html(db, caller, person_id, reason)
    return Response(content=html, media_type="text/html; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/hr/documents")
def hr_documents(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_documents(db, caller)


@router.get("/hr/documents/search")  # before /hr/documents/{slug}, which would otherwise match "search"
def hr_documents_search(q: str = Query(max_length=2000), caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_documents_search(db, caller, q)


class HrAskIn(BaseModel):
    question: str = Field(max_length=2000)


@router.post("/hr/documents/ask")
def hr_documents_ask(body: HrAskIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_documents_ask(db, caller, body.question, get_provider())


@router.get("/hr/documents/{slug}")
def hr_document(slug: str, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.hr_document(db, caller, slug)


# ---------------- senior management ----------------

@router.get("/exec/overview")
def exec_overview(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.exec_overview(db, caller)


@router.get("/exec/steps/{step}/managers")
def exec_step_managers(step: str, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.exec_step_managers(db, caller, step)


@router.get("/exec/teams/{department_id}/managers")
def exec_team_managers(department_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return services.exec_team_managers(db, caller, department_id)


# ---------------- learning guide ----------------

@router.get("/learning")
def learning_overview(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.overview(db, caller)


@router.get("/learning/library/{slug}")
def learning_doc(slug: str, caller: Caller = Depends(current_caller)):
    return learning.library_doc(slug)


@router.post("/learning/goals/{goal_id}/plan")
def learning_plan(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.make_plan(db, caller, goal_id, get_provider())


class StepIn(BaseModel):
    done: bool


@router.put("/learning/plans/{plan_id}/steps/{week}")
def learning_step(plan_id: int, week: int, body: StepIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.set_step(db, caller, plan_id, week, body.done)


class AskIn(BaseModel):
    question: str = Field(max_length=2000)


@router.post("/learning/ask")
def learning_ask(body: AskIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.ask(db, caller, body.question, get_provider())


class QuizIn(BaseModel):
    goal_id: int | None = None
    topic: str | None = Field(default=None, max_length=200)


@router.post("/learning/quiz")
def learning_quiz(body: QuizIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.make_quiz(db, caller, body.goal_id, body.topic, get_provider())


class QuizAnswersIn(BaseModel):
    answers: list[int] = Field(max_length=10)


@router.post("/learning/quiz/{quiz_id}/answers")
def learning_quiz_answers(quiz_id: int, body: QuizAnswersIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.submit_quiz(db, caller, quiz_id, body.answers)


class ToolIn(BaseModel):
    goal_id: int | None = None
    topic: str | None = Field(default=None, max_length=200)


@router.post("/learning/notes")
def learning_notes(body: ToolIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.make_notes(db, caller, body.goal_id, body.topic, get_provider())


@router.post("/learning/flashcards")
def learning_cards(body: ToolIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.make_cards(db, caller, body.goal_id, body.topic, get_provider())


@router.get("/learning/goals/{goal_id}/flashcards")
def learning_cards_latest(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"set": learning.latest_cards(db, caller, goal_id)}


class CardMarkIn(BaseModel):
    status: str = Field(max_length=10)


@router.put("/learning/flashcards/{cards_id}/cards/{index}")
def learning_card_mark(cards_id: int, index: int, body: CardMarkIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.mark_card(db, caller, cards_id, index, body.status)


@router.post("/learning/practice")
def learning_practice(body: ToolIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.make_practice(db, caller, body.goal_id, body.topic, get_provider())


@router.get("/learning/goals/{goal_id}/practice")
def learning_practice_latest(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"practice": learning.latest_practice(db, caller, goal_id)}


class AttemptIn(BaseModel):
    attempt: str = Field(max_length=8000)


@router.post("/learning/practice/{practice_id}/attempt")
def learning_practice_attempt(practice_id: int, body: AttemptIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.review_attempt(db, caller, practice_id, body.attempt, get_provider())


@router.get("/learning/goals/{goal_id}/weak-areas")
def learning_weak_areas(goal_id: int, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return learning.weak_areas(db, caller, goal_id, get_provider())


# ---------------- reminders ----------------

@router.get("/reminders")
def reminders_inbox(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.inbox(db, caller)


@router.get("/reminders/unread")
def reminders_unread(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"unread": reminders.unread_count(db, caller)}


@router.get("/reminders/recipients")
def reminders_recipients(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return {"recipients": reminders.recipients(db, caller), "topics": reminders.TOPICS}


class ReminderDraftIn(BaseModel):
    recipient_id: int
    topic: str = Field(max_length=30)


@router.post("/reminders/draft")
def reminders_draft(body: ReminderDraftIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.draft(db, caller, body.recipient_id, body.topic, get_provider)


class ReminderIn(BaseModel):
    recipient_id: int
    topic: str = Field(max_length=30)
    message: str = Field(max_length=2000)
    drafted_by_ai: bool = False


@router.post("/reminders")
def reminders_send(body: ReminderIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.send(db, caller, body.recipient_id, body.topic, body.message, body.drafted_by_ai)


class ReminderActionIn(BaseModel):
    action: str = Field(max_length=10)


@router.post("/reminders/{reminder_id}/status")
def reminders_mark(reminder_id: int, body: ReminderActionIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.mark(db, caller, reminder_id, body.action)


@router.get("/reminders/suggestions")
def reminders_suggestions(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.suggestions(db, caller, get_provider)


@router.get("/reminders/summary")
def reminders_summary(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return reminders.summary(db, caller, get_provider)


# ---------------- reopened Jira issues ----------------

@router.get("/jira/reopened")
def jira_reopened(refresh: bool = True, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    """Linked issues reopened in Jira, for the caller's goals and their reports' goals (shown on Home).
    refresh=false skips the Jira call and only re-checks stored links, for cheap polling."""
    return reopened.reopened_links(db, caller, refresh)


# ---------------- HR: organisation export and import ----------------

@router.get("/hr/org/export")
def hr_org_export(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    body = org_sync.export_csv(db, caller)
    name = f"beontrack-organisation-{settings().today.isoformat()}.csv"
    return PlainTextResponse(body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


class OrgImportIn(BaseModel):
    csv: str = Field(max_length=1_100_000)


class OrgApplyIn(OrgImportIn):
    file_sha256: str = Field(min_length=64, max_length=64)


@router.post("/hr/org/import/preview")
def hr_org_import_preview(body: OrgImportIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return org_sync.preview(db, caller, body.csv)


@router.post("/hr/org/import/apply")
def hr_org_import_apply(body: OrgApplyIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return org_sync.apply(db, caller, body.csv, body.file_sha256)
