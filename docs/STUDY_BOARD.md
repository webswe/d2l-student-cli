# Offline personal study board

`d2l study` manages a personal plan from explicitly named saved snapshot files. It never
authenticates, opens a browser, contacts Brightspace, or writes to Brightspace. A manual
`done` state means only that **you marked your planning action done**. A saved provider
submission-status string is an observation and never changes that state.

```powershell
d2l study create fictional-snapshot.json --output board-v1.json
d2l study create fictional-snapshot.json --assignment 1:10 --output selected-board.json
d2l study show board-v1.json
d2l study add board-v1.json "Review lecture notes" --priority high --note "Chapter 2" --target-date 2027-02-01 --output board-v2.json
d2l study update board-v2.json --task 70a7dc98-49e8-4d3c-a923-5639ca8ea859 --state in_progress --output board-v3.json
d2l study show board-v3.json --hide-notes --format markdown --output study-report.md
d2l study reconcile board-v3.json fictional-later-snapshot.json --json
```

Action IDs are generated UUIDs and appear in `show` and the `add` confirmation. Supply
the exact ID to `update`; titles are never used to select an action. `create` imports
successful saved assignment listings by default. Repeat `--assignment COURSE_ID:ASSIGNMENT_ID`
to import only named identities, or use `--no-import-assignments` to create an
empty board. A selected ID absent from a successful assignment read is refused;
an ambiguous duplicate ID cannot be selected. Failed or unrequested assignment
reads contribute no actions and remain visible in source metadata. Duplicate provider IDs in one course are imported with
`identity_ambiguous: true`; their later identity is never assumed. Identical assignment
titles with distinct IDs remain distinct. Imported references contain course ID and code,
provider assignment ID, displayed title, displayed due date, displayed submission-status
string, and source coverage. Grades, points, announcements, URLs, and raw snapshot data
are not copied. A board records capture metadata as provenance; snapshot v1 does not
verify institutional origin.

## Manual fields and revisions

States are `todo`, `in_progress`, `done`, and `deferred`. Priorities are `low`,
`normal`, and `high`. Both are manual. `update` accepts `--state`, `--priority`,
`--note`, `--clear-note`, `--target-date`, and `--clear-target-date`. Notes have a
500-character maximum. A personal target is an ISO calendar date (`YYYY-MM-DD`),
separate from the provider's displayed, possibly unrecognized or timezone-naive due
string. No date is inferred and no clock comparison creates an overdue label.

Every `add` or `update` requires a **new explicit `--output` JSON filename**. The
previous file is unchanged. The new document increments `revision`, retains the same
`board_id`, and records the SHA-256 of the exact previous file as `parent_sha256`.
Keep earlier files to recover an earlier plan; pass that earlier file to `show` or use
it as the input for a new revision. The CLI does not discover revisions, create
automatic filenames, or overwrite. A destination that already exists or aliases the
input is refused. Output parent folders must exist and cannot be symlinks or Windows
junctions. Paths with traversal, unsafe names, or executable extensions are refused.
The exclusive exporter writes and flushes a private temporary file, hard-links it to
the new destination, then removes the temporary name. A publication failure leaves
the previous board intact and no new final file.

## Reports and reconciliation

`show` defaults to text and at most 50 actions. It includes counts for all actions,
manual state and priority totals, matching actions, shown actions, and those omitted
by the limit. Assignment actions are grouped by course, with a separate personal
actions section. Filter by `--state`, `--priority`, `--course-id`, or
`--kind assignment|personal`; `--limit` accepts 1–200. Text and Markdown reports escape
untrusted text and omit URL-like strings. `--hide-notes` removes notes from displayed
and exported reports, including JSON. `--json` emits a versioned report. `--output`
exports one new `.txt`, `.md`/`.markdown`, or `.json` file using the secure exclusive
exporter. No output file is created without that option.

`reconcile BOARD.json NEWER.json` is **read-only** and requires the newer snapshot's
aware capture timestamp to be later than the board source timestamp. It compares only
assignment `(course_id, provider_id)` pairs. It reports still observed, changed
displayed title/due/status, not observed with the strongest saved page-boundary
evidence, incomplete coverage, failed or unrequested source, absent course, and
ambiguous identity. A missing row never proves deletion. A changed submission-status
string never marks a personal action done. The command changes no board field, never
refreshes saved labels or dates, and makes no claim of verified same-origin continuity.
Results default to 100 references, with `--limit` accepting 1–200; counts identify
shown and omitted references.

## JSON contracts and limits

The board file has `kind: student_study_board`, `schema_version: 1`, `board_id`,
`created_at`, `revised_at`, `revision`, nullable `parent_sha256`, `source`, and
`actions`. `source` has `generated_at`, `partial`, `requested_sources`,
`assignment_reads` (course ID, status, nullable completeness), and
`same_origin_verified: false`. Each action has `id`, `title`, manual `state`, manual
`priority`, nullable `note`, nullable personal `target_date`, and nullable observed
`assignment`. Null means no value was authored or observed; it never means a
verified negative provider finding. Unknown keys, duplicate action IDs, malformed
values, and future schema versions are rejected. Arrays and file bytes are bounded.

The `show --json` envelope has `kind: student_study_board_report`,
`schema_version: 1`, `offline: true`, board metadata, `source`, `counts`, `filters`,
bounded `actions`, `provider_state_verified: false`, and
`planning_state_manual: true`. The `reconcile --json` envelope has
`kind: student_study_reconciliation`, `schema_version: 1`, `offline: true`, board
and capture metadata, `same_origin_verified: false`,
`planning_state_changed: false`, reference counts, and bounded `observations`.
Existing snapshot and report JSON contracts are unchanged. A future incompatible
board version requires explicit CLI support; it is never silently accepted.

Board input and output are limited to 5 MiB, 1,000 actions, 100 source course reads,
200 characters per title or displayed assignment field, 500 characters per note,
and 200 shown records per report. Snapshot input follows its existing 5 MiB,
100-course, 50,000-record limits. If a snapshot has more than 1,000 importable
assignments, creation fails without writing a board; use `--no-import-assignments`
to start an empty board.

Errors use fixed codes on stderr and a nonzero exit status; they do not echo file
contents, notes, paths, or parser exceptions. Invalid board or snapshot input and
publication failures exit 1. Invalid options or rejected output destinations exit 2.
JSON stdout is one object on success and empty on failure.

Common board codes are `invalid_board`, `unsupported_schema`, `malformed_json`,
`board_too_large`, `too_many_tasks`, `invalid_assignment_identity`,
`invalid_assignment_selection`, `duplicate_selection`,
`unknown_assignment_selection`, `ambiguous_assignment_selection`,
`invalid_title`, `invalid_state`, `invalid_priority`, `invalid_note`,
`invalid_target_date`, `unknown_task`, `conflicting_changes`, and
`no_change_requested`. Snapshot input retains the fixed codes in
[SNAPSHOT_COMPARE.md](SNAPSHOT_COMPARE.md). Output path and publication errors
include `destination_exists`, `parent_is_link`, `name_not_portable`,
`extension_mismatch`, `write_failed`, and `publish_failed`; see
[REPORT_EXPORT.md](REPORT_EXPORT.md).

## Local privacy and limitations

Boards and reports can contain personal notes and assignment labels. The CLI does
not encrypt them at rest. On Windows, permissions are inherited from the destination
folder. Choose a private, nonsynchronized folder if local privacy matters. The CLI
does not upload notes, transmit them to Brightspace, log them automatically, or
interpret them as Markdown/HTML instructions or shell commands.

Snapshot completeness and provider origin are unverified. The board is a personal
planning record, not a submission tracker or provider audit log. Reconciliation is
limited to saved assignment listings; it does not refresh the board or infer academic
completion from grades, statuses, or dates.
