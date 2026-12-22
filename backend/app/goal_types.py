"""The four goal types. A goal's `category` holds one of these labels.

The hints tell employees what belongs under each type (wording from the product owner, 19 December 2026).
"""

GOAL_TYPES = [
    {"key": "customer_success", "label": "Customer Success",
     "hint": "Customer stories and bugs: fixes, escalations and outcomes customers notice."},
    {"key": "company", "label": "Organization Goals",
     "hint": "Making improvements in the product, processes and the team."},
    {"key": "own", "label": "Personal Goals",
     "hint": "Your own learning, for example learning AI tools and setups."},
    {"key": "future", "label": "Future Goals",
     "hint": "Upcoming work you are preparing for, for example working on HSC App features."},
]
LABELS = [t["label"] for t in GOAL_TYPES]
CUSTOMER_SUCCESS = "Customer Success"

# Jira issue types that count as customer work, so they are suggested for a Customer Success goal.
CUSTOMER_ISSUE_TYPES = {"Bug", "Story"}

# How the older eight categories map onto the four types (used by the seed and for any older data).
FROM_OLD_CATEGORY = {
    "Customer and operational impact": "Customer Success",
    "Quality and reliability": "Customer Success",
    "Delivery and project outcomes": "Organization Goals",
    "Technical development and engineering excellence": "Organization Goals",
    "Process improvement": "Organization Goals",
    "Leadership, mentoring and collaboration": "Organization Goals",
    "Learning and development": "Personal Goals",
}

NOT_AGREED = {"draft", "pending_approval", "rejected"}  # goals that are not agreed: waiting for the manager, or rejected by them


# What a person did on a Jira issue. They can pick several. (The older single roles are still read and shown as the closest of these.)
CONTRIBUTION_ROLES = {"development": "Development", "qa_validation": "QA validation", "implementation": "Implementation", "db_changes": "DB changes",
                      "design_impl": "Design implementation", "pr_review": "PR review", "pr_merge": "PR merge", "others": "Others"}
_LEGACY_ROLES = {"owner": "development", "implementer": "development", "reviewer": "pr_review", "investigator": "others", "coordinator": "others", "mentor": "others"}


def roles_of(roles, role) -> list[str]:
    """Work types from a stored list, else from the older single role mapped to the closest one."""
    chosen = [r for r in (roles or []) if r in CONTRIBUTION_ROLES]
    return chosen or [role if role in CONTRIBUTION_ROLES else _LEGACY_ROLES.get(role, "others")]


def link_roles(link) -> list[str]:
    """The work types of a Jira link."""
    return roles_of(link.contribution_roles, link.contribution_role)
