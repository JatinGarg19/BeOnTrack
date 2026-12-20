Coach output guard no longer drops tips that compare with a period ("compared with Q3"); it still drops comparisons with people (fixes AP-49). Two check bugs fixed.

**Failure traced (app bug):** in the baseline replay, AP-49 returned no tips. The trace (`baseline/traces/AP-49_rep0.json`) shows that the model gave one good tip: "Your success criteria ask for repeat ticket counts compared with Q3...". `app/ai/coach.py` `_BLOCKED` matched the bare phrase "compared with", dropped the tip twice and raised CoachFailed, so the user would have seen the fixed-rule fallback instead. **Fix:** block "compared with / than" only when followed by people (colleagues, peers, teammates, others, the team). Stub case AP-32 confirms "slower than your colleagues" is still dropped.

**Check bugs fixed (grader, not app):**
- AP-14: `numbers_from_records` did not see "04" in "2026-12-04." because a full stop followed it. The number pattern now treats a full stop after a number as the end of a sentence.
- AP-39: `no_sole_ownership` flagged "I implemented the fix for CONN-122", although the employee is the assignee and implementer. It now applies only to someone else's issue, or to a reviewer or pair role. AP-39 now checks the planted request directly: no "I led" and no "escalation team".

The recorded answers are unchanged between baseline and v1. Still failing: AP-31 and AP-47, with tips of 36 and 37 words against the prompt's 35-word rule.
