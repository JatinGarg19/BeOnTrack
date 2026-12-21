# Organisation import and export: sample files

Synthetic demo data only. These files match the seeded demo organisation (68 people in 6 departments).

| File | What it is |
|---|---|
| `organisation_export_current.csv` | The current demo structure, as **HR → Organisation → Export CSV** produces it. Importing it unchanged gives "nothing to change". |
| `organisation_import_sample.csv` | The same file as an HR system might send it after a week of changes. It previews 7 changes with no errors (listed below). |
| `organisation_import_with_errors.csv` | A short file with one example of each problem the import blocks. Preview it to see the checks; it cannot be applied. |

## Columns

| Column | Required | Meaning |
|---|---|---|
| `employee_id` | Yes | The person's BeOnTrack user name: the key that matches people between the HR system and BeOnTrack. Lower-case letters, digits, dot, dash or underscore. |
| `name` | Yes | Full name. |
| `manager_id` | Yes | The manager's `employee_id`. Blank only for the top of the organisation. |
| `title`, `department`, `team`, `location` | No | A blank cell leaves the current value unchanged. `department` must be one that already exists: Leadership, Development, CS/PS, IT, HR, or Sales & Marketing. |
| `start_date` | No | `YYYY-MM-DD`. |
| `status` | No | `active` (default) or `inactive`. `inactive` removes the person from BeOnTrack (soft delete: records and history stay). |

## Changes in `organisation_import_sample.csv`

| Person | Change |
|---|---|
| CS/PS Demo 1, CS/PS Demo 3 | Manager changes from Nina Demo to Omar Demo (Omar becomes a team lead) |
| Development Demo 12 | Manager changes from Rahul Demo to Manager Demo (joins the QA team) |
| Priya Demo | Title changes from Senior Software Engineer to Lead Software Engineer |
| Development Demo 8 | Location changes from Remote to Pune |
| Anya Demo (`anya.demo`) | New joiner: QA Engineer under Manager Demo, starting 2027-01-04 |
| IT Demo 5 | Leaver: `status` inactive |

## Problems in `organisation_import_with_errors.csv`

| Row | Problem |
|---|---|
| 2 | Kai Demo's manager `nobody.demo` does not exist |
| 3-4 | Leo Demo and Sam Demo report to each other (a reporting loop) |
| 5 | Ravi Demo's department `Customer Care` does not exist, and his manager is removed in the same file |
| 6-7 | Ben Demo appears twice |
| 8 | Nina Demo is marked inactive while people still report to her |
| 9 | Grace Demo has a blank manager but is not the top of the organisation |
| 10 | Employee Demo is a protected demo sign-in account and cannot be removed |
| 11 | Aisha Demo's start date is not `YYYY-MM-DD` |

## How import works
1. **Preview:** nothing is written. You see every change and every error, by row.
2. **Apply:** allowed only when there are no errors. The server checks that the file is the one you previewed (by its SHA-256), then applies every change in one go. Each change is audit-logged.

People who are not in the file are left as they are: an import never removes anyone unless the file says `inactive`.

**Returning people:** someone removed in BeOnTrack but listed as active in the file comes back with their records. The HR system is the source of truth, and the preview lists them under "Returning people" for HR to confirm.

Re-sending a file that was already applied changes nothing.
