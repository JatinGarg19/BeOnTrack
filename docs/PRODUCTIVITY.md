# BeOnTrack productivity impact

Status: **updated 22 December 2026 with measured runs reported by the team.** No number on this page is estimated or invented by the tool; the yearly savings are calculated from the team's figures.

## The recurring task
Every quarter, each employee writes a self-appraisal against their agreed goals, and each manager reviews one per direct report. To write theirs, the employee has to:
- find the Jira work they did;
- match it to goals;
- recall what each issue achieved;
- write it up with evidence.

Through the quarter, nothing reminds them which goals are falling behind.

## Who it is for
All employees except admin staff: everyone in an appraisal cycle writes a self-appraisal, and every people manager also reviews their reports.

## What BeOnTrack automates
| Step | Without BeOnTrack | With BeOnTrack |
|---|---|---|
| Find the quarter's Jira work | Search Jira by hand: assigned, commented, logged work | One list of issues the user worked on, with a suggested goal for each |
| Link work to goals | Notes or a spreadsheet | Linked automatically on refresh (the employee can change or remove each link), kept as evidence with the contribution role |
| Write the self-appraisal | From memory and searches | A drafted self-appraisal: a 1–2 line description of each linked issue, every claim cited, and the employee edits it |
| Stay on track | Nothing until review time | Weekly status, reminders and up to 3 tips |
| Manager review prep | Read the appraisal and check Jira by hand | Evidence summary per goal, with unsourced claims flagged |

## Named users
| Name and role | Their statement | Date |
|---|---|---|
| Adheesh Patariya, Employee | "This will make appraisals process smooth." | 21 December 2026 |
| Pankaj Bharti (ran the timed tasks) | "It will save time at the end of the year for searching and typing long text, reviewing tasks for each team member." | 22 December 2026 |

## Time saved (measured)
Each task was done twice on the synthetic demo data, by hand and in BeOnTrack, and timed.

| Task | Frequency | Who ran it | By hand | In BeOnTrack | Saved per year per person |
|---|---|---|---|---|---|
| Gather and link evidence (run covered 100 Jira issues) | Weekly | Pankaj Bharti | 10+ min | 1 min | at least 9 min × 52 weeks = at least 468 min ≈ **8 hours or more** |
| Write the self-appraisal | Quarterly | Pankaj Bharti | 3–4 hours (180–240 min) | 30 min | 150–210 min × 4 quarters = 600–840 min = **10–14 hours** |
| Manager review per report | Quarterly | the team (reported as matching the estimate) | 60 min | 15 min | 45 min × 4 quarters = 180 min = **3 hours per direct report** |

- **Per employee:** about **18–22 hours a year or more** (weekly linking plus the quarterly self-appraisal).
- **Per manager:** the same, plus about **3 hours a year for each direct report** they review (for example 15 hours for a manager with 5 reports).
- The by-hand linking time is a lower bound ("10+ minutes"), so the real saving there is at least this much.

How the figures were obtained: **Measured** (brief anchor 5). One timed run of each task on the synthetic demo data, reported by the team on 22 December 2026; the manager review was reported as matching the earlier estimate (60 minutes by hand, 15 in BeOnTrack). Earlier estimates (21 December 2026) for weekly linking were 30 minutes by hand and 2 in BeOnTrack; the measured run replaces them.

## Limits
- All data is synthetic. Time on real Jira and real goals may differ.
- One run per task, by one person; more runs would give a firmer median.
- Time saved is not the only goal: the drafts also cut unsourced claims, because every claim must cite a record.
