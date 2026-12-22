"""Adds random (but repeatable) dummy work logs (time spent) to every issue in the mock Jira fixture, in Jira Cloud v3 shape.

Run once:  backend\\.venv\\Scripts\\python.exe scripts\\add_dummy_jira_worklogs.py
Everyone who is the assignee, a past assignee or a work-log author of an issue gets one to three entries. Synthetic data only.
Re-running replaces the work logs with the same ones (fixed seed).
"""
import json
import os
import random
from datetime import datetime, timedelta

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "data", "mock_jira", "conn_issues.json")
NAMES = {"acc-employee": "Employee Demo", "acc-kai": "Kai Demo", "acc-manager": "Manager Demo", "acc-priya": "Priya Demo",
         "acc-leo": "Leo Demo", "acc-sam": "Sam Demo", "acc-ravi": "Ravi Demo"}
HOURS = {"Bug": [1, 2, 3, 4, 6], "Task": [1, 2, 3, 4, 8], "Story": [3, 4, 6, 8, 12, 16]}  # stories take longer on average


def main():
    data = json.load(open(PATH, encoding="utf-8"))
    rng = random.Random(11)
    for issue in data["issues"]:
        f = issue["fields"]
        accounts = []
        a = (f.get("assignee") or {}).get("accountId")
        for acc in [a, *issue.get("_assignee_history", []), *issue.get("_worklog_authors", [])]:
            if acc and acc not in accounts:
                accounts.append(acc)
        updated = datetime.fromisoformat((f.get("updated") or "2026-12-10T10:00:00").replace("Z", "").split("+")[0])
        pool = HOURS.get(f["issuetype"]["name"], HOURS["Task"])
        logs = []
        for acc in ([] if rng.random() < 0.4 else accounts):  # about 4 in 10 issues have no work log at all: their effort comes from the comments
            for n in range(rng.randint(1, 3)):
                logs.append({"author": {"accountId": acc, "displayName": NAMES.get(acc, acc)},
                             "timeSpentSeconds": rng.choice(pool) * 3600 // (1 if n == 0 else 2),
                             "started": (updated - timedelta(days=rng.randint(1, 12))).strftime("%Y-%m-%dT%H:%M:%S.000+0000")})
        f["worklog"] = {"worklogs": logs, "total": len(logs)}
    json.dump(data, open(PATH, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("work logs added to", len(data["issues"]), "issues")


if __name__ == "__main__":
    main()
