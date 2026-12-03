# Offline personal study board

`d2l study plan BOARD.json` gives a bounded, read-only view of manual states,
priorities and personal target dates with notes hidden by default. Add the
board to a [student workspace](STUDENT_WORKSPACE.md) for academic context.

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

For regular use, `find`, `batch`, `history`, `compare`, and `restore` help manage
revisions without a directory scan or in-place edit. A complete fictional
PowerShell workflow follows. Each filename is chosen explicitly by the student:

```powershell
d2l study create fictional-snapshot.json --output board-v1.json
d2l study add board-v1.json "Review lecture notes" --output board-v2.json
d2l study find board-v2.json --query "lecture"
# Copy the exact action ID from the find result into changes.json (example below).
d2l study batch board-v2.json changes.json --output board-v3.json
d2l study history board-v1.json board-v2.json board-v3.json
d2l study compare board-v2.json board-v3.json --format markdown
d2l study restore board-v3.json board-v2.json --output board-v4.json
d2l study show board-v4.json
```

`changes.json` is a UTF-8 JSON file authored by the student. For the example,
replace the fictional UUID with the ID returned by `find`:

```json
{
  "kind": "student_study_batch_changes",
  "schema_version": 1,
  "operations": [
    {"op_id": "start", "op": "set", "task_id": "70a7dc98-49e8-4d3c-a923-5639ca8ea859", "field": "state", "value": "in_progress"},
    {"op_id": "focus", "op": "set", "task_id": "70a7dc98-49e8-4d3c-a923-5639ca8ea859", "field": "priority", "value": "high"},
    {"op_id": "prepare", "op": "add", "title": "Prepare seminar questions", "priority": "normal", "note": null, "target_date": null}
  ]
}
```

Operations run in array order. Multiple `set` operations for one action are
allowed; the last value for that field wins. `op_id` values are unique within
the document, use 1–40 ASCII letters, digits, `_`, or `-`, and identify the
resulting ID for an `add`. A newly added task cannot be targeted by a later
operation in the same batch. `set` accepts exact action UUIDs and these fields:
`state`, `priority`, `note`, `target_date`, and `title` for personal actions.
Set `note` or `target_date` to `null` to clear it. Assignment-linked action
titles cannot be renamed through batch. All operations and the final board are
validated before one new file is exclusively published; a failure publishes
nothing. Notes are never interpreted as commands.

## Finding, comparing, and recovering revisions

`find BOARD.json --query TEXT` searches action IDs, titles, manual state and
priority, personal target dates, course IDs and codes, and assignment provider
IDs using Unicode NFKC case folding. It does not search or show personal notes.
Filter by `--state`, `--priority`, `--course-id`, or `--kind personal|assignment`;
`--limit` defaults to 50 and accepts 1–200. Results contain exact action IDs,
counts for matching, shown, and omitted actions, and optional course context.
The query is not echoed in JSON output. Duplicate titles stay separate by ID.

`history BOARD1.json [BOARD2.json ...]` reads only 1–20 named board files. It
sorts them by revision number, rejects duplicate numbers and different board
identities, and checks the actual SHA-256 bytes when two supplied revisions are
adjacent. A `verified_adjacent` link means the newer file records the earlier
file's hash. `missing_intermediate` means one or more revisions were not
supplied; it is not proof of corruption. `parent_hash_mismatch` means the
supplied adjacent files do not match. The overall status is
`verified_supplied_chain`, `incomplete`, or `inconsistent`. A single revision
1 is a valid supplied root. `--summary` shows only the first and latest
supplied entries while preserving totals and gap information. Hashes do not
authenticate the author and do not prove that omitted files or a later current
revision do not exist.

`compare OLD.json NEW.json` requires the same board ID, creation time, and
source metadata, then matches actions by UUID. It reports added or absent
personal actions and changed manual title, state, priority, target date, or
note flag. Saved assignment reference changes appear separately as field names,
without implying a provider event. Old and new values are shown for changed
manual fields other than notes. Note contents are **never** included. The
relationship is `verified_adjacent`, `parent_hash_mismatch`, or
`nonadjacent_unverified`. Nonadjacent files reveal endpoint differences only;
intermediate edits are unknown. An absent action does not prove provider
deletion. The default limit is 100 changes, maximum 200; observed, shown, and
omitted counts remain separate.

`restore CURRENT.json EARLIER.json --output NEW.json` creates a new revision
whose direct parent hash is the current file. It restores manual fields for
matching action IDs, revives earlier actions missing from the current file,
and retains actions added later. Provider observations on actions present in
the current file stay current; a revived action necessarily retains the
earlier file's saved observation. Both inputs and the new board share a board
ID, creation time, and source metadata. The earlier revision must be lower
and no later in time. If it is adjacent, its hash must match; a nonadjacent
source is accepted with an explicit unverified relationship. The confirmation
names the restoration source revision, but board v1 records only its direct
parent, the current file. Keep the earlier file if you need to audit the
restoration source. Neither input is altered. Restoring again from another
earlier file creates another new revision and retains all previous files.

`history`, `compare`, and `find` are read-only and support text, Markdown,
versioned JSON, and optional explicit `--output` export. `batch` and `restore`
require a new `.json` output path. No command discovers files automatically,
creates a background index, or contacts Brightspace.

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

History accepts at most 20 named boards and 40 MiB total input; each board
retains the 5 MiB limit. A batch changes file is at most 64 KiB and contains
1–100 operations. The final board still has at most 1,000 actions and 5 MiB.
Search and comparison show at most 200 actions or changes. All file inputs
must be regular files, with no symlink at the named input. The loader checks
file identity after opening, but a concurrent replacement with an alias of
the same file could still race on some filesystems; do not treat revision
hashes as digital signatures.

New JSON v1 report kinds are `student_study_history`,
`student_study_comparison`, `student_study_search`, and the restore
confirmation `student_study_restore_report`. Every report has `offline: true`
and a board ID. History carries ordered entries, link states, gaps, counts,
and a false author-authentication flag. Comparison carries relationship,
bounded value-free change records and a false note-disclosure flag. Search
carries bounded action identifiers and excludes notes. Restore confirmation
records current/source/new revision numbers and counts of restored, revived,
and retained actions. The restore confirmation is printed to stderr and is
not embedded in the board v1 file. The existing board, snapshot, `show`, and
`reconcile` JSON contracts are unchanged.

New fixed input codes include `different_board`, `duplicate_revision`,
`inconsistent_creation`, `inconsistent_source`, `inconsistent_chronology`,
`revision_order`, `parent_hash_mismatch`, `invalid_history_count`,
`history_too_large`, `invalid_changes`, `changes_too_large`,
`invalid_operation_count`, `duplicate_operation`, `unsupported_operation`,
`invalid_field`, and `cannot_rename_assignment`. Invalid input or change
content exits 1; rejected output paths exit 2. No JSON stdout is emitted on
failure. Notes, paths, parser exceptions and credentials are absent from
diagnostics.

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
