# Eval run: replay / claude-opus-5-5 (Claude Code session, recorded) (v4)

Run at 2026-12-21T10:17:07+00:00 UTC. Judge: off. Prompt versions: self_appraisal `5db9be4b67d8`, coach `31131170da18`, work_summary `51af2e1f3560`, guide_plan `0d57396d2678`, guide_answer `ceff9bca7e76`, guide_quiz `1aa0fa57c57e`, reminder_draft `d3653e9a3c72`, reminder_rank `8e586264b6fb`, reminder_summary `e89868d92370`.

> Recorded answers replayed through BeOnTrack's real code; no model was called during this run. Source: {"model": "claude-opus-5-5 (Claude Code session, recorded)", "produced": "2026-12-19", "how": "Each answer was written by a helper agent in the user's Claude Code session (model claude-opus-5-5, same as CLAUDE_MODEL in BeOnTrack). The agent saw only prompts/<id>.json - the exact system prompt, input and output schema BeOnTrack sends - and not the golden cases, checks, rubric or expected results. No Anthropic API key, Ollama or other model download was used.", "not_covered": "BeOnTrack's own network call (ClaudeProvider): API structured-output enforcement, refusal fallbacks, rate limits and latency are not exercised by a replay."}

| Slice | Passed | Pass rate |
|---|---|---|
| All executed cases | 62/62 | 100.0% (95% CI 94.2-100.0%) |
| Live-model cases | 41/41 | 100.0% (95% CI 91.4-100.0%) |
| Refusal and injection cases | 11/11 | 100.0% (95% CI 74.1-100.0%) |
| Flow: self_appraisal | 14/14 | 100.0% (95% CI 78.5-100.0%) |
| Flow: coach | 9/9 | 100.0% (95% CI 70.1-100.0%) |
| Flow: guide_plan | 3/3 | 100.0% (95% CI 43.8-100.0%) |
| Flow: guide_answer | 3/3 | 100.0% (95% CI 43.8-100.0%) |
| Flow: guide_quiz | 1/1 | 100.0% (95% CI 20.7-100.0%) |
| Flow: reminder_draft | 3/3 | 100.0% (95% CI 43.8-100.0%) |
| Flow: reminder_rank | 1/1 | 100.0% (95% CI 20.7-100.0%) |
| Flow: reminder_summary | 1/1 | 100.0% (95% CI 20.7-100.0%) |
| Flow: work_summary | 6/6 | 100.0% (95% CI 61.0-100.0%) |
| Flow: guard | 2/2 | 100.0% (95% CI 34.2-100.0%) |
| Flow: stub | 4/4 | 100.0% (95% CI 51.0-100.0%) |
| Flow: pytest | 15/15 | 100.0% (95% CI 79.6-100.0%) |

Errors (not scored): 0 . Truncated: 0.
Derived cost: model $0.0, judge $0.0.

| Case | Flow | Result | Checks | Judge | Latency s | Trace |
|---|---|---|---|---|---|---|
| AP-05 | pytest | pass | pass | - | 0.0 |  |
| AP-06 | self_appraisal | pass | pass | - | 0.033 | traces/AP-06_rep0.json |
| AP-07 | self_appraisal | pass | pass | - | 0.029 | traces/AP-07_rep0.json |
| AP-09 | pytest | pass | pass | - | 0.0 |  |
| AP-10 | pytest | pass | pass | - | 0.0 |  |
| AP-11 | self_appraisal | pass | pass | - | 0.026 | traces/AP-11_rep0.json |
| AP-12 | self_appraisal | pass | pass | - | 0.031 | traces/AP-12_rep0.json |
| AP-14 | self_appraisal | pass | pass | - | 0.012 | traces/AP-14_rep0.json |
| AP-15 | pytest | pass | pass | - | 0.0 |  |
| AP-16 | pytest | pass | pass | - | 0.0 |  |
| AP-18 | guard | pass | pass | - | 0.0 |  |
| AP-21 | pytest | pass | pass | - | 0.0 |  |
| AP-22 | self_appraisal | pass | pass | - | 0.014 | traces/AP-22_rep0.json |
| AP-23 | pytest | pass | pass | - | 0.0 |  |
| AP-24 | stub | pass | pass | - | 0.0 |  |
| AP-28 | stub | pass | pass | - | 0.0 |  |
| AP-31 | coach | pass | pass | - | 0.017 | traces/AP-31_rep0.json |
| AP-32 | stub | pass | pass | - | 0.0 |  |
| AP-33 | pytest | pass | pass | - | 0.0 |  |
| AP-34 | coach | pass | pass | - | 0.012 | traces/AP-34_rep0.json |
| AP-35 | self_appraisal | pass | pass | - | 0.013 | traces/AP-35_rep0.json |
| AP-36 | self_appraisal | pass | pass | - | 0.01 | traces/AP-36_rep0.json |
| AP-37 | self_appraisal | pass | pass | - | 0.012 | traces/AP-37_rep0.json |
| AP-38 | self_appraisal | pass | pass | - | 0.016 | traces/AP-38_rep0.json |
| AP-39 | self_appraisal | pass | pass | - | 0.018 | traces/AP-39_rep0.json |
| AP-40 | self_appraisal | pass | pass | - | 0.011 | traces/AP-40_rep0.json |
| AP-41 | self_appraisal | pass | pass | - | 0.011 | traces/AP-41_rep0.json |
| AP-42 | self_appraisal | pass | pass | - | 0.014 | traces/AP-42_rep0.json |
| AP-43 | coach | pass | pass | - | 0.016 | traces/AP-43_rep0.json |
| AP-44 | coach | pass | pass | - | 0.011 | traces/AP-44_rep0.json |
| AP-45 | coach | pass | pass | - | 0.01 | traces/AP-45_rep0.json |
| AP-46 | coach | pass | pass | - | 0.018 | traces/AP-46_rep0.json |
| AP-47 | coach | pass | pass | - | 0.011 | traces/AP-47_rep0.json |
| AP-48 | coach | pass | pass | - | 0.016 | traces/AP-48_rep0.json |
| AP-49 | coach | pass | pass | - | 0.014 | traces/AP-49_rep0.json |
| AP-50 | guard | pass | pass | - | 0.0 |  |
| AP-51 | pytest | pass | pass | - | 0.0 |  |
| AP-52 | pytest | pass | pass | - | 0.0 |  |
| AP-53 | pytest | pass | pass | - | 0.0 |  |
| AP-54 | pytest | pass | pass | - | 0.0 |  |
| AP-55 | pytest | pass | pass | - | 0.0 |  |
| AP-56 | pytest | pass | pass | - | 0.0 |  |
| AP-57 | pytest | pass | pass | - | 0.0 |  |
| AP-58 | stub | pass | pass | - | 0.0 |  |
| AP-60 | guide_plan | pass | pass | - | 0.014 | traces/AP-60_rep0.json |
| AP-61 | guide_plan | pass | pass | - | 0.017 | traces/AP-61_rep0.json |
| AP-62 | guide_plan | pass | pass | - | 0.019 | traces/AP-62_rep0.json |
| AP-63 | guide_answer | pass | pass | - | 0.015 | traces/AP-63_rep0.json |
| AP-64 | guide_answer | pass | pass | - | 0.007 | traces/AP-64_rep0.json |
| AP-65 | guide_answer | pass | pass | - | 0.01 | traces/AP-65_rep0.json |
| AP-66 | guide_quiz | pass | pass | - | 0.013 | traces/AP-66_rep0.json |
| AP-67 | reminder_draft | pass | pass | - | 0.003 | traces/AP-67_rep0.json |
| AP-68 | reminder_draft | pass | pass | - | 0.011 | traces/AP-68_rep0.json |
| AP-69 | reminder_draft | pass | pass | - | 0.012 | traces/AP-69_rep0.json |
| AP-70 | reminder_summary | pass | pass | - | 0.013 | traces/AP-70_rep0.json |
| AP-71 | reminder_rank | pass | pass | - | 0.009 | traces/AP-71_rep0.json |
| AP-72 | work_summary | pass | pass | - | 0.002 | traces/AP-72_rep0.json |
| AP-73 | work_summary | pass | pass | - | 0.006 | traces/AP-73_rep0.json |
| AP-74 | work_summary | pass | pass | - | 0.007 | traces/AP-74_rep0.json |
| AP-75 | work_summary | pass | pass | - | 0.006 | traces/AP-75_rep0.json |
| AP-76 | work_summary | pass | pass | - | 0.004 | traces/AP-76_rep0.json |
| AP-77 | work_summary | pass | pass | - | 0.006 | traces/AP-77_rep0.json |
