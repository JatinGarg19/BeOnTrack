"""Adds random (but repeatable) dummy comments to every issue in the mock Jira fixture, in Jira Cloud v3 shape.

Run once:  backend\\.venv\\Scripts\\python.exe scripts\\add_dummy_jira_comments.py
Synthetic text only. Re-running replaces the comments with the same ones (fixed seed).
"""
import json
import os
import random
from datetime import datetime, timedelta

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "data", "mock_jira", "conn_issues.json")
AUTHORS = [("acc-kai", "Kai Demo"), ("acc-sam", "Sam Demo"), ("acc-priya", "Priya Demo"), ("acc-leo", "Leo Demo"), ("acc-manager", "Manager Demo")]
DONE = ["Verified on staging; the change behaves as expected.", "Merged after review. No regressions in the integration tests.",
        "Rolled out to the pilot sites and watched the logs for a day. All quiet.", "Added tests that cover the failure case we saw in production.",
        "Documented the change in the runbook so support can use it.", "Setup time in the pilot dropped from 12 to 8 minutes."]
DOING = ["First version is up for review; still checking edge cases.", "Reproduced the problem locally and narrowed it down to the retry path.",
         "Waiting on feedback from the pilot team before finishing.", "Pairing on this tomorrow; the approach looks sound.",
         "Half of the checklist is done; the rest depends on the new settings page."]
TODO = ["Picked for next sprint. Needs a quick design check first.", "Not started yet; waiting for the earlier fix to land."]
REOPENED = ["Seen again after the last release, so reopening to look at it properly.", "The first fix covered only part of the cases; more work needed."]
BUG = ["Customer confirmed the fix on their side.", "Added a clearer error message so support can spot this quickly."]


def adf(text):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def main():
    data = json.load(open(PATH, encoding="utf-8"))
    rng = random.Random(7)
    for issue in data["issues"]:
        f = issue["fields"]
        status = f["status"]["name"]
        pool = DONE if status == "Done" else REOPENED if status == "Reopened" else TODO if status == "To Do" else DOING
        if f["issuetype"]["name"] == "Bug" and status == "Done":
            pool = pool + BUG
        texts = rng.sample(pool, k=min(len(pool), rng.randint(1, 3)))
        updated = datetime.fromisoformat((f.get("updated") or "2026-12-10T10:00:00").replace("Z", "").split("+")[0])
        comments = []
        for n, t in enumerate(texts):
            who = rng.choice(AUTHORS)
            when = updated - timedelta(days=(len(texts) - n) * rng.randint(1, 3))
            comments.append({"id": f"{issue['key']}-c{n + 1}", "author": {"accountId": who[0], "displayName": who[1]}, "body": adf(t),
                             "created": when.strftime("%Y-%m-%dT%H:%M:%S.000+0000")})
        f["comment"] = {"comments": comments, "total": len(comments)}
    json.dump(data, open(PATH, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print("comments added to", len(data["issues"]), "issues")


if __name__ == "__main__":
    main()
