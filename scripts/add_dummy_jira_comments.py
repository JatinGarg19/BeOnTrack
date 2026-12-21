"""Adds random (but repeatable) dummy comments to every issue in the mock Jira fixture, in Jira Cloud v3 shape.

Run once:  backend\\.venv\\Scripts\\python.exe scripts\\add_dummy_jira_comments.py
The person who worked on an issue (assignee, past assignee, work-log author) gets a first and a last comment that show what kind of work it
was (code fix, config fix, a check, or "need more info", sometimes with a reply from a colleague and the work that followed), plus
a colleague's comment now and then. Synthetic text only. Re-running replaces the comments with the same ones (fixed seed).
"""
import json
import os
import random
from datetime import datetime, timedelta

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "data", "mock_jira", "conn_issues.json")
NAMES = {"acc-employee": "Employee Demo", "acc-kai": "Kai Demo", "acc-manager": "Manager Demo", "acc-priya": "Priya Demo",
         "acc-leo": "Leo Demo", "acc-sam": "Sam Demo", "acc-ravi": "Ravi Demo"}
OTHERS = ["acc-kai", "acc-sam", "acc-priya", "acc-leo", "acc-manager"]
START = ["Picked this up and reproduced it locally.", "Taking this one; looking at the logs first.", "Started on this, checking where it goes wrong."]
CODE_END = ["Fixed in the retry logic and added tests; the pull request is merged.", "Patched the handler, added a regression test and merged the PR.",
            "Refactored the sync step to fix this; tests pass and the change is merged."]
CONFIG_END = ["Changed the timeout property in the connector config; verified on staging.", "It was a setting: updated the yaml for the pilot environment and checked it.",
              "Flipped the feature flag in the environment settings and confirmed it works."]
CHECK_END = ["Verified on staging; the behaviour is as expected.", "Reviewed the change and checked it against the pilot logs. Looks good."]
INFO_ASK = ["I need more info: which environment does this happen in?", "Waiting for details. Can you clarify the steps to reproduce?",
            "Need more info from the customer before I can continue."]
INFO_REPLY = ["It only happens on the pilot site; logs are attached.", "Steps added to the description; it fails after a connector restart."]
OTHER = ["Thanks for picking this up.", "Customer confirmed the fix on their side.", "Added to the release notes."]


def adf(text):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def main():
    data = json.load(open(PATH, encoding="utf-8"))
    rng = random.Random(7)
    for issue in data["issues"]:
        f = issue["fields"]
        status = f["status"]["name"]
        workers = []
        for acc in [(f.get("assignee") or {}).get("accountId"), *issue.get("_assignee_history", []), *issue.get("_worklog_authors", [])]:
            if acc and acc not in workers:
                workers.append(acc)
        updated = datetime.fromisoformat((f.get("updated") or "2026-12-10T10:00:00").replace("Z", "").split("+")[0])
        thread = []  # (account, text)
        for acc in workers:
            if status in ("To Do",):
                continue
            scenario = rng.choices(["code", "config", "check", "info_answered", "info_waiting"], weights=[40, 20, 10, 20, 10])[0]
            if status in ("In Progress", "In Review", "Reopened") and scenario == "check":
                scenario = "code"
            thread.append((acc, rng.choice(START)))
            if scenario == "code":
                thread.append((acc, rng.choice(CODE_END)))
            elif scenario == "config":
                thread.append((acc, rng.choice(CONFIG_END)))
            elif scenario == "check":
                thread.append((acc, rng.choice(CHECK_END)))
            elif scenario == "info_answered":
                thread += [(acc, rng.choice(INFO_ASK)), (rng.choice([o for o in OTHERS if o != acc]), rng.choice(INFO_REPLY)),
                           (acc, rng.choice(CODE_END + CONFIG_END))]
            else:  # still waiting for the information
                thread.append((acc, rng.choice(INFO_ASK)))
        if not thread or rng.random() < 0.4:
            thread.append((rng.choice([o for o in OTHERS if o not in workers] or OTHERS), rng.choice(OTHER)))
        comments = []
        for n, (acc, text) in enumerate(thread):
            when = updated - timedelta(days=(len(thread) - n) * rng.randint(1, 2), hours=rng.randint(0, 5))
            comments.append({"id": f"{issue['key']}-c{n + 1}", "author": {"accountId": acc, "displayName": NAMES.get(acc, acc)}, "body": adf(text),
                             "created": when.strftime("%Y-%m-%dT%H:%M:%S.000+0000")})
        f["comment"] = {"comments": comments, "total": len(comments)}
    json.dump(data, open(PATH, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("comments added to", len(data["issues"]), "issues")


if __name__ == "__main__":
    main()
