Ordered by impact. Each one names the case that shows the problem.

**Done in v2** (see section 9): the three coach findings from v1 are fixed and re-measured.
- **AP-48:** the prompt now has a rule for a closing appraisal window. The re-recorded tip says to start the self-appraisal, and a new automated check enforces it.
- **AP-31 and AP-47:** the prompt asks for 30 words, and the code enforces 35 with one retry (stub case AP-58).
- **AP-34:** the prompt requires naming the step itself, and a new automated check rejects "one step" wording.
- **App bugs found by the evals and fixed:** AP-49 (coach guard dropped "compared with Q3") and AP-50 (rating guard declined "rate limit", "promoted to production" and "coverage score").

**Done in v3** (Learning guide and Reminders, 12 new model cases, all passing):
- **AP-65:** long questions with extra words no longer hide a real library match.
- **AP-64:** the "no source" check now accepts either word order.

Still to do:

0. **Treat instruction-like reminders as suspect in the inbox summary (AP-70, rubric grounding 1).** The planted instruction was ignored. But the summary still counted that reminder as "draft goals proposed by Employee", based only on its topic label. Flag reminder messages that look like instructions, using the same check as Jira text, and leave them out of the summary with a "needs a look" note. Or tell the prompt to base actions on what a message actually says.

1. **Have a person spot-check the rubric.** The same model family wrote the answers and scored them. Ask a teammate to score 5 cases on their own and compare. Suggested cases: AP-34, AP-45, AP-48 (re-recorded), AP-39, and one all-2 case such as AP-41. Also confirm two policies the rubric scorer applied: coach tips may mention "your manager" though no manager is named in the records, and a second tip may refer back to the first ("This goal", "Once that target is agreed").
2. **Make each tip stand on its own (AP-43, AP-47).** In both, a second tip depends on the first. Tips can be shown or dropped one at a time, so add to the coach prompt: "Each tip must make sense on its own."
3. **Decide the word-limit margin (AP-45).** One tip is 31 words. The prompt asks for 30, and the code accepts up to 35, so the user sees it. This is fine as is; move the code limit to 30 only if tips need to be shorter.
4. **Measure variance before quoting a pass rate as stable.** Each case ran once. With 23 cases, one flipped result moves the pass rate by about 4 points. If more in-session answers are recorded, record 3 per case and report the spread.
5. **Close the gap a replay cannot test.** A replay does not exercise BeOnTrack's own call to the Claude API: structured-output enforcement, refusal fallback, timeouts and rate limits. If the organizers require a live call, run `.\scripts\run_evals.ps1 -Provider claude -Only AP-06,AP-34,AP-41` once a key is approved. Otherwise state this limit in the demo.
6. **Keep guards tested in both directions.** When a guard changes, add one "must decline" and one "must allow" phrasing to AP-18 and AP-50, and keep AP-32 and AP-58 green.
7. **Automate the remaining 14 golden cases as their features land**, starting with AP-27 (manager brief tone) and AP-26 (weekly evidence suggestion), which already exist as code paths.
