"""Adds random (but repeatable) dummy status history and pull requests to every issue in the mock Jira fixture.

Run once:  backend\\.venv\\Scripts\\python.exe scripts\\add_dummy_jira_history.py
History follows Jira's changelog shape (status changes with dates). Pull requests are a fixture-only field `_pull_requests`
(what a Jira development panel would give a live adapter). Synthetic data only; re-running gives the same result (fixed seed).
"""
import json
import os
import random
from datetime import datetime, timedelta

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "data", "mock_jira", "conn_issues.json")


def main():
    data = json.load(open(PATH, encoding="utf-8"))
    rng = random.Random(23)
    for issue in data["issues"]:
        f = issue["fields"]
        who = (f.get("assignee") or {}).get("accountId") or "acc-kai"
        status = f["status"]["name"]
        end = datetime.fromisoformat((f.get("updated") or "2026-12-10T10:00:00").replace("Z", "").split("+")[0])
        steps = ["To Do", "In Progress"]
        if status in ("In Review", "Done", "Reopened"):
            steps.append("In Review")
        if status in ("Done", "Reopened"):
            steps.append("Done")
        if status == "Reopened":
            steps.append("Reopened")
        stay = {"To Do": 1, "In Progress": rng.choice([1, 2, 3, 5, 7]), "In Review": rng.choice([1, 2, 3]), "Done": 1, "Reopened": 1}
        t = end - timedelta(days=sum(stay[s] for s in steps[1:]))
        histories = []
        for prev, cur in zip(steps, steps[1:]):
            t += timedelta(days=stay[prev] if prev != "To Do" else 0)
            histories.append({"created": t.strftime("%Y-%m-%dT%H:%M:%S.000+0000"), "author": {"accountId": who},
                              "items": [{"field": "status", "fromString": prev, "toString": cur}]})
        issue["changelog"] = {"histories": histories}
        if issue["fields"]["issuetype"]["name"] != "Task" or rng.random() < 0.5:
            if rng.random() < 0.65:
                size = rng.choice([8, 25, 60, 120, 250, 450, 700])
                issue["_pull_requests"] = [{"author": who, "additions": int(size * 0.7), "deletions": int(size * 0.3),
                                            "reviewRounds": rng.choice([1, 1, 2, 3, 4]), "daysOpen": rng.choice([1, 2, 3, 6, 9])}]
    json.dump(data, open(PATH, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("history and pull requests added to", len(data["issues"]), "issues")


if __name__ == "__main__":
    main()
