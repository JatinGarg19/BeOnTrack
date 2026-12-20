"""BeOnTrack MCP server (blueprint v2.2 section 10.2). Run: python -m app.mcp_server

No tool takes a user ID. The caller is fixed by a signed context in BEONTRACK_CONTEXT, which the API (or, for the demo,
`python -m app.mcp_context employee.demo`) creates. Tools are read-only except draft_self_appraisal, which saves a draft only.
"""
import os

from mcp.server.mcpserver import MCPServer  # MCP Python SDK 2.x (FastMCP in 1.x)

from . import services
from .ai.provider import get_provider
from .db import session
from .models import SelfAppraisal, User
from .security import build_caller, read_context

mcp = MCPServer("beontrack", instructions="Read-only BeOnTrack goal and evidence tools for the signed-in user. Drafts only; never submits.")


def _caller(db):
    token = os.environ.get("BEONTRACK_CONTEXT", "")
    user = db.get(User, read_context(token))
    if not user or not user.is_active:
        raise PermissionError("unknown caller")
    return build_caller(db, user)


@mcp.tool()
def get_my_goals() -> list[dict]:
    """The caller's goals in the current review cycle, with evidence coverage (not a score)."""
    with session() as db:
        return services.list_my_goals(db, _caller(db))


@mcp.tool()
def get_goal_evidence(goal_id: int) -> dict:
    """Linked Jira snapshots and other evidence for one goal the caller may see. Returns an error for any other goal."""
    with session() as db:
        return services.goal_evidence(db, _caller(db), goal_id)


@mcp.tool()
def search_jira_candidates() -> dict:
    """Resolved and active Jira issues the caller is assigned to or watches, with allowlisted fields. Read-only."""
    with session() as db:
        return services.search_jira_candidates(db, _caller(db))


@mcp.tool()
def get_my_appraisal() -> dict | None:
    """The caller's self-appraisal for the current cycle, if one exists."""
    with session() as db:
        caller = _caller(db)
        cycle = services.current_cycle(db)
        ap = db.query(SelfAppraisal).filter_by(cycle_id=cycle.id, employee_id=caller.id).first()
        return services.appraisal_out(db, ap) if ap else None


@mcp.tool()
def get_stay_on_track() -> dict:
    """The caller's daily and weekly status, follow-up reminders and up to three tips for their own goals. Read-only."""
    with session() as db:
        return services.coach(db, _caller(db), get_provider)


@mcp.tool()
def draft_self_appraisal() -> dict:
    """Creates or refreshes the caller's draft self-appraisal. It never submits; the employee submits in the app."""
    with session() as db:
        return services.draft_self_appraisal(db, _caller(db), get_provider())


if __name__ == "__main__":
    mcp.run()
