"""Prints a signed MCP caller context for a demo user (DEMO_MODE only). Usage: python -m app.mcp_context employee.demo"""
import sys

from .config import settings
from .db import session
from .models import User
from .security import issue_context

if __name__ == "__main__":
    if not settings().demo_mode:
        sys.exit("DEMO_MODE must be true to issue demo MCP contexts.")
    with session() as db:
        user = db.query(User).filter_by(username=sys.argv[1]).first()
        if not user:
            sys.exit("Unknown user")
        print(issue_context(user.id))
