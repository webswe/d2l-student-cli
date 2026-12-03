# Offline student workspace and personal plan

To explore without an account, use the checked-in
[fictional demonstration](../examples/fictional/README.md). Real saved
snapshots, boards and reports remain private even when values are hidden;
see [safe sharing](SAFE_SHARING.md).

For an assistant-facing, date-filtered academic JSON view without manual board
state, use [student situation](AGENT_ACADEMIC_INTELLIGENCE.md). Its displayed
calendar-date filters require explicit dates from the caller.

`d2l student workspace CURRENT.json` opens one explicitly named saved academic
snapshot. Add `--board BOARD.json` for manually tracked actions and
`--previous PREVIOUS.json` for observed changes. The command is offline: it
does not load credentials, browse for nearby files, contact Brightspace, or
write an input file. A board is optional and is never created implicitly.

```powershell
d2l student workspace current.json
d2l student workspace current.json --board board-v3.json
d2l student workspace current.json --board board-v3.json --previous earlier.json
d2l student workspace current.json --json
d2l student workspace current.json --format markdown --output workspace.md
d2l study plan board-v3.json --priority high --target-to 2027-02-28
d2l guide study-board
```

The workspace shows capture time, saved course count, source statuses, observed
record counts, coverage and a bounded course list. Each source can be
`success`, `failed` or `not_requested`. A successful read with zero saved rows
is an **empty observation**; failed and unrequested reads have unknown counts.
`below_page_size_boundary` is only page-boundary evidence, not a provider-wide
total. The readiness section keeps those distinctions. No announcement body,
submission completion, official grade calculation or announcement read state is
inferred. `--show-grades` opts into one saved displayed grade per shown course;
grade values are otherwise absent.

With a board, the workspace shows its ID and revision, manual state and priority
counts, personal target-date coverage, assignment-linked and standalone action
counts, and a bounded action preview. Assignment references are associated by
course ID and provider assignment ID. The report distinguishes still observed,
ambiguous, unrepresented course, failed or unrequested source, and uncertain
non-observation. It does not update the board. A matching ID does not prove the
board and snapshot came from the same institution. Board revision lineage is
not verified from one file. The source snapshot named by the board need not be
the current snapshot; the association is an observation only.

`--previous` requires a strictly earlier capture timestamp. Changes reuse the
snapshot comparison engine and report a bounded summary and field names without
old or new grade values. The files' origin and institutional audit status stay
unverified. Incomparable sources remain explicit.

## Personal planning view

`d2l study plan BOARD.json` groups actions by manually chosen state: in progress,
to do, deferred, and done. Within each group, high priority appears before
normal and low, then explicitly entered personal target dates. Each action
shows its exact UUID, title, manual fields, personal target date and course
association. A saved provider due date is separately labeled. The percentage
marked done is **personal planning progress**, never academic completion.

Use `--state`, `--priority`, `--course-id`, `--kind assignment|personal`,
`--target-from YYYY-MM-DD`, `--target-to YYYY-MM-DD` and `--limit` to narrow
the view. Date bounds are inclusive and apply only to manually entered target
dates. No current-time or provider-due-date assumption is made. Notes are
hidden by default, including in JSON; `--show-notes` explicitly includes them.
`study show` retains its existing note behavior, so use `--hide-notes` there
when sharing a report.

Workspace defaults to 20 courses and 20 actions, with maximums of 100 and 200.
The plan defaults to 50 actions, maximum 200. Each report supplies shown and
omitted counts. Snapshot and board loaders each enforce 5 MiB regular-file
limits, strict UTF-8 JSON, duplicate-key rejection, and schema validation.
Three named inputs are bounded by 15 MiB total. Text, Markdown and versioned
JSON can be sent to stdout or to an explicit new file with `--output`; the
existing exclusive exporter refuses overwrite and unsafe destinations. It
uses a same-directory temporary file and hard link, with ordinary residual
filesystem races around validation and external directory changes.

New JSON envelopes are `student_workspace`, `student_study_plan`, and
`student_guided_workflow`, each `schema_version: 1` and `offline: true`.
Workspace includes `snapshot`, `totals`, `readiness`, bounded `courses`, optional
`board`, optional `comparison`, flags about evidence, and inert
`suggested_commands`. Plan includes `counts`, `selection`, bounded `actions`,
shown/omitted counts and explicit manual/provider flags. Guide includes the
selected topic, available topics, command templates and notes. Existing JSON
contracts are unchanged. Input failures produce fixed, path-free error codes;
invalid options exit 2, invalid input exits 1. Successful `--json` writes only
JSON to stdout.

## Fictional end-to-end walkthrough

The first command below reads the user's Brightspace account using the existing
approved GET-only snapshot path. Subsequent commands use named local files.
Choose fresh output filenames for every save and board revision.
First run `d2l setup` for local instructions, then `d2l auth login` and complete
the browser login yourself. Those two commands do not run as part of the guide.

```powershell
d2l setup
d2l auth login
d2l snapshot --json --output current.json
d2l snapshot inspect current.json
d2l study create current.json --no-import-assignments --output board-v1.json
d2l study add board-v1.json "Review lecture notes" --priority high --target-date 2027-02-01 --output board-v2.json
d2l study find board-v2.json --query "Review lecture notes"
# Copy the exact action UUID printed by find into the next command.
d2l study update board-v2.json --task ACTION-UUID --state in_progress --output board-v3.json
d2l student workspace current.json --board board-v3.json
d2l study plan board-v3.json
# After explicitly saving another snapshot to a new file:
d2l snapshot --json --output later.json
d2l snapshot compare current.json later.json
d2l student workspace later.json --board board-v3.json --previous current.json
d2l guide revisions
```

The guide prints templates and never runs them. There is no automatic
scheduling, background synchronization or provider write. Replace
`ACTION-UUID` with the UUID printed by `study find`.
