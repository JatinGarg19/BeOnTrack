"""How much effort a person put into a Jira issue, as High / Medium / Low. Follows backend/data/skills/effort/SKILL.md.

Hours are worked out inside and never shown: the screens only say "Effort taken: High, Medium or Low".
1. Work logs by this person: their sum.
2. No work log: read this person's own comments. Their first and last comment say what kind of work it was (code fix, config fix, a check, or
   "need more info"). While an issue waits for information no time counts; it starts again with the work after a colleague's reply.
3. Status history (days In Progress, reopened) and pull requests (size, review rounds) correct the comment-based estimate.
4. Nothing at all: half an hour.
5. The kinds of work the person selected on the link (development, QA validation, implementation, DB changes, design implementation, PR review,
   PR merge, others) set a minimum when there is no work log (see ROLE_HOURS). Several selected kinds add up, the largest in full and a quarter of each other.
"""
import re

from .goal_types import CONTRIBUTION_ROLES

LOW_BELOW, MEDIUM_BELOW = 2.0, 6.0  # hours: under 2 is Low, 2 to under 6 is Medium, 6 and over is High
HOURS = {"code": 4.0, "config": 1.5, "check": 1.0}
BASELINE = 0.5
# the least effort each kind of work stands for, used only when there is no work log (see data/skills/effort/SKILL.md)
ROLE_HOURS = {"development": 4.0, "implementation": 4.0, "design_impl": 4.0, "db_changes": 2.0, "qa_validation": 1.5, "pr_review": 1.0, "pr_merge": 0.5, "others": 0.5}
CAP = 24.0

_WORDS = {
    "info": ("need more info", "needs more info", "more information", "please provide", "waiting for", "can you clarify", "need details", "blocked on"),
    "config": ("config", "setting", "property", "yaml", "environment", "flag", "toggle"),
    "code": ("fixed", "patched", "refactor", "added tests", "regression test", "merged", "pull request", " pr ", "code", "handler"),
    "check": ("verified", "reproduced", "reviewed", "checked", "looks good"),
}


def kind_of(text: str) -> str | None:
    """What a comment says about the work: info, config, code or check (the first match, in that order of priority), or None."""
    t = f" {re.sub(r'\s+', ' ', (text or '').lower())} "
    for kind in ("info", "config", "code", "check"):
        if any(w in t for w in _WORDS[kind]):
            return kind
    return None


def _from_comments(comments: list[dict], account: str) -> tuple[float, str]:
    mine_idx = [i for i, c in enumerate(comments) if c.get("account") == account]
    if not mine_idx:
        return BASELINE, "no work log or comment"
    # needs more information: nothing counts until a colleague replies; then only the work after that reply counts
    last_info = max((i for i in mine_idx if kind_of(comments[i].get("text", "")) == "info"), default=None)
    start = 0
    if last_info is not None:
        reply = next((i for i in range(last_info + 1, len(comments)) if comments[i].get("account") != account), None)
        if reply is None:
            return 0.0, "waiting for more information"
        start = reply + 1
    mine = [comments[i] for i in mine_idx if i >= start and kind_of(comments[i].get("text", "")) != "info"]
    if not mine:
        return BASELINE, "information arrived, no work yet"
    kinds = [kind_of(mine[0].get("text", "")), kind_of(mine[-1].get("text", ""))]
    hours = max((HOURS.get(k, 0.0) for k in kinds), default=0.0)
    names = {"code": "a code fix", "config": "a config fix", "check": "a check"}
    kind = next((k for k in ("code", "config", "check") if k in kinds), None)
    return (hours or BASELINE), (f"your comments show {names[kind]}" if kind else "your comments")


def role_floor(roles: list[str] | None) -> float:
    """The minimum hours for the kinds of work selected: the largest in full plus a quarter of each of the others."""
    vals = sorted((ROLE_HOURS[r] for r in (roles or []) if r in ROLE_HOURS), reverse=True)
    return (vals[0] + 0.25 * sum(vals[1:])) if vals else 0.0


def estimate_hours(fields: dict | None, account: str | None, roles: list[str] | None = None) -> tuple[float, str]:
    """(hours, basis) for this person on the issue described by a Jira snapshot's allowlisted fields."""
    f = fields or {}
    logged = (f.get("time_by_account") or {}).get(account or "", 0)
    if logged > 0:
        return logged / 3600, "Jira work logs"
    hours, basis = _from_comments(f.get("comments") or [], account or "")
    extra = []
    if hours > 0:  # a correction only makes sense when some work was counted
        for pr in f.get("pull_requests") or []:
            if pr.get("account") == account:
                hours += 3.0 if pr.get("size", 0) > 400 else 1.5 if pr.get("size", 0) > 100 else 0.0
                hours += 1.0 if pr.get("rounds", 1) >= 3 else 0.0
                extra.append("pull request")
        h = f.get("history") or {}
        hours += 1.0 if h.get("in_progress_days", 0) >= 5 else 0.0
        hours += 1.5 if h.get("reopened") else 0.0
        if h.get("in_progress_days", 0) >= 5 or h.get("reopened"):
            extra.append("history")
    if extra:
        basis += " and " + " and ".join(dict.fromkeys(extra))
    floor = role_floor(roles)
    if hours > 0 and floor > hours:  # nothing is counted while the issue waits for information (hours is 0 then)
        hours = floor
        basis += " and the work you selected (" + ", ".join(CONTRIBUTION_ROLES[r] for r in roles if r in CONTRIBUTION_ROLES) + ")"
    return min(hours, CAP), basis


def level(hours: float) -> str:
    return "low" if hours < LOW_BELOW else "medium" if hours < MEDIUM_BELOW else "high"


def effort_level(fields: dict | None, account: str | None, roles: list[str] | None = None) -> dict:
    hours, basis = estimate_hours(fields, account, roles)
    return {"effort": level(hours), "effort_basis": basis}
