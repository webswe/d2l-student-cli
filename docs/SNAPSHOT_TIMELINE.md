# Offline record timeline

`d2l snapshot timeline FILE1.json FILE2.json [...] --course ID --source SOURCE --id RECORD_ID` shows how
**one assignment or announcement** looked in each of several saved snapshots, without signing in. Where
[`snapshot history`](SNAPSHOT_HISTORY.md) summarizes everything, the timeline follows a single record. It is an
analysis of the supplied files, not a verified Brightspace audit history.

```text
d2l snapshot inspect sept.json --course 101 --source assignments      # find the record id first
d2l snapshot timeline sept.json oct.json nov.json --course 101 --source assignments --id 55
d2l snapshot timeline sept.json oct.json --course 101 --source announcements --id 9 --json
```

## Identifying a record

`snapshot history-search FILES --query TEXT` lists matching records across the same files with a ready
`timeline` command template (see [SNAPSHOT_HISTORY_SEARCH.md](SNAPSHOT_HISTORY_SEARCH.md)).

* Identity is the **course id plus the provider record id**: `(course, assignment id)` or
  `(course, announcement id)`. Titles are never identities.
* `snapshot inspect FILE --course 101 --source assignments` (or `--search TEXT`) prints each record's `id`;
  use it as `--id`. There is no separate identifier-search command.
* Supported sources: `assignments`, `announcements`. **Grade items cannot be traced**: they have no verified
  provider id (a label or position is not an identity), so `--source grades` exits 2 with an explanation.
* `--course` and `--id` must be numeric; all selection options are validated before any file is read (exit 2).

## Inputs, limits and ordering

The input pipeline is the same one `snapshot history` uses: 2 to 20 explicitly named files (counted before
reading; nothing is discovered), the unchanged bounded loader (regular non-link file, 5 MiB, strict UTF-8 and
JSON, schema v1, course and record caps), 64 MiB / 400,000 records in total, ordering by each file's own
offset-aware `generated_at` instant (never by name or argument order), refusal of equal instants and of
naive/invalid timestamps, and a changed-file check between the two passes. The second pass keeps only a
*reduced* document (the selected record) for each side of a transition, so memory stays bounded. Errors are
`cannot build timeline: <code>` with, where known, the 1-based input position (exit 1); never a path or content.
Options: `--format text|markdown`, `--json`, `--output PATH` (the existing exclusive, no-overwrite export).

## Observation states (one per snapshot)

| State | Meaning |
| --- | --- |
| `observed` | Exactly one record has that id; its saved fields are shown. |
| `not_observed` | The source was read ok, no record has that id, and that read carried the strongest coverage evidence (stopped below the page-size boundary). Still not proof of deletion. |
| `missing_insufficient_evidence` | Read ok, no record has that id, but coverage was not proven complete: absence is **not** established. |
| `ambiguous` | More than one record has that id; nothing is compared by value. |
| `source_failed` | The source read failed when saved (fixed error code shown). |
| `source_not_requested` | The source was not requested when the snapshot was taken. |
| `course_not_present` | The course is not in that snapshot. |

Shown fields (displayed strings, bounded and sanitized): assignments - title, displayed due date, submission
status, score; announcements - title and whether a body is present (a body change is reported as a change,
the body is never shown). Due dates are provider-displayed wall-clock values without a verified timezone;
nothing is classified overdue, late, due soon or completed, and no grade is calculated.

## Transitions (adjacent snapshots)

N snapshots give N observations and N-1 transitions. Each transition is decided by the existing comparison
engine run on the two reduced documents, so its statuses and evidence rules are the comparison command's:

| Result | Meaning |
| --- | --- |
| `unchanged` | Observed in both with no displayed-field change. |
| `changed` | Observed in both; `changes[]` lists each field with `old` and `new` (or `changed: true` for a body). |
| `newly_observed` | First seen in the newer file. This is **not** evidence the record was newly created in Brightspace. |
| `not_observed` | Absent from the newer file with boundary evidence in both reads. Not proof of deletion. |
| `unknown_due_to_incomplete_source` | Absent from the newer file without proof of removal. |
| `ambiguous` | The identity appears more than once. |
| `incomparable` | The source failed or was not requested on a side; `reason` carries the engine's code. |
| `course_only_in_newer` / `course_only_in_older` / `course_absent_in_both` / `not_present_in_either` | Presence outcomes. |

A record that disappears and reappears is reported as the saved observations plus `reappeared_after_gap`;
nothing is inferred about what happened between captures, and intermediate edits are invisible.

## Origin limitation

Snapshot schema v1 has no provider-origin identifier, so matching course ids do not prove the files describe the
same Brightspace origin. The output always says `Origin verified: no` (`origin_verified: false`). Supply only
snapshots you know came from the same institution. No origin is looked up and the schema is unchanged.

## Privacy and offline behavior

No network request, Credential Manager access, saved-session load, browser, configuration load or provider
service is used (tests poison all of them), inputs are never modified, and nothing is written unless `--output`
is given. Output is sanitized to bounded single lines with URL text removed, control and bidi characters
stripped and Markdown escaped. Announcement bodies, detail references and raw errors are never printed.
Selecting one record does print its displayed assignment values (due date, status, score) because that is the
purpose of the command; exports are academic records, so store them accordingly.

## JSON (`snapshot_record_timeline`, `schema_version` 1)

Top level: `kind`, `offline: true`, `origin_verified: false`, `origin_note`, `evidence_note`, `timeline_note`,
`record` (`course_id`, `source`, `record_id`, `identity`), `snapshot_count`, `observations[]`,
`transition_count`, `transitions[]`, `summary`, `has_uncertainty`.

* `observations[]`, chronological: `order`, `supplied_position`, `generated_at`, `partial`, `state` (above),
  `course` (`code`, `name`; `null` when the course is absent), `source_state` (`status`, `completeness`,
  `error_code`; `null` when the course is absent), `record` (assignments: `title`, `due_date`,
  `submission_status`, `score`; announcements: `title`, `body_present`; `null` unless `observed`) and
  `match_count` (records with that id; 0 when the source was not read ok).
* `transitions[]`: `index`, `from_order`, `to_order`, `result` (above), `reason` (nullable), `changes[]`
  (`field` with `old`/`new`, or `changed: true`; empty unless `changed`) and `note` (nullable).
* `summary`: `observed_snapshots`, `observation_states` (counts), `unavailable_snapshots`, `missing_snapshots`,
  `ambiguous_snapshots`, `observed_field_changes`, `transitions_by_result`, `reappeared_after_gap`.
* `has_uncertainty` is true when any observation is not `observed`/`not_observed` or any transition is
  `incomparable`, `unknown_due_to_incomplete_source` or `ambiguous`.

Existing `snapshot_comparison`, `snapshot_inspection` and `snapshot_history` envelopes are unchanged.
