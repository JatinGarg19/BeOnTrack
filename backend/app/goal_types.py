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
