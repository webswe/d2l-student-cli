# First-time student evaluation: participant walkthrough

**Status: prepared, not yet conducted with an independent participant.** This
walkthrough uses only the [fictional example bundle](../examples/fictional/README.md).
You do not need a Brightspace account, institution configuration or browser
login. Please do not use your own academic files during this evaluation.

## Before starting

Use Windows PowerShell on a Windows 10/11 computer with Python 3.11, 3.12 or
3.13, Git and `uv`. Install from the [source-preview instructions](../README.md#install-on-windows):
clone this repository and run `uv sync --locked`. Downloading the source and
dependencies needs network access. The separate Chromium download is only for
manual live login and is **not needed** for this offline evaluation. Then open
PowerShell in the repository root. Use `& .\.venv\Scripts\d2l.exe` for the
tasks so the demo commands themselves need no network.

Please work through the tasks in order. You may use repository documentation,
`--help` and `guide` whenever you wish. Say when you are unsure, need a hint,
or see an error. There is no expectation that you memorize commands. Use new
filenames for any exports or board revisions. Do not run `auth login`, bare
`snapshot`, or any command that would contact Brightspace.

| Task | Starting point | Your goal |
|---|---|---|
| 1. First launch | Source installed; repository root open | Find the installed version and the list of commands. |
| 2. Live versus offline | No login performed | Identify which commands need a browser/provider and which use only named files. Explain where you found the distinction. |
| 3. Open evidence | Fictional `current.json` available | Inspect the saved snapshot and identify the three courses. |
| 4. Understand sources | Same file | Find one successful empty assignment observation and one failed assignment read. Say why neither proves all assignments are known. |
| 5. Historical review | Fictional `previous.json` also available | Identify one observed change and one source that cannot be compared. |
| 6. Personal plan | Fictional board revisions 1–4 available | Locate the latest board, its manually done action, and the personal planning percentage. |
| 7. Maintain a plan | Latest fictional board available | Add a fictional personal action to a new board file, find its exact UUID, and mark it in progress in another new revision. |
| 8. Unified workspace | Current, previous and latest board available | Open one view that combines saved evidence, board actions and historical context. |
| 9. Safe export | Workspace available | Export a Markdown report to a new filename; observe what happens if you repeat that output filename. |
| 10. Recovery and privacy | Same fictional files | Try a missing filename, find the recovery guidance, and identify which files or report options could expose grades, notes or announcement text. |

If you cannot complete a task, stop at that point and describe what you
expected. The observer may give a hint and record that assistance was needed.
The [observer checklist](FIRST_TIME_STUDENT_OBSERVER.md) has the success
criteria; it should be kept separate from the participant's task list.

## Feedback without private data

Afterward, describe only the task number, command name, wording that confused
you, error code, and what you expected. Do not send screenshots, terminal
transcripts, absolute local paths, environment variables, account or school
names, cookies, credentials, real academic records, board files or exported
reports. The example files are fictional, but the same commands can later
handle private data. Participation and feedback are voluntary.
