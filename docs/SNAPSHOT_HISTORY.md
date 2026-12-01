# Offline snapshot history

`d2l snapshot history FILE1.json FILE2.json [...]` summarizes what **several saved snapshots displayed**
over time, without signing in. It orders the files by their own timestamps and compares each *consecutive*
pair with the existing comparison engine ([SNAPSHOT_COMPARE.md](SNAPSHOT_COMPARE.md)). It is an observation
of saved files, not an authoritative Brightspace audit record. To explore one file use
[SNAPSHOT_INSPECT.md](SNAPSHOT_INSPECT.md); to follow a single assignment or announcement across the same files use
[`snapshot timeline`](SNAPSHOT_TIMELINE.md); to find which record to follow, use
[`snapshot history-search`](SNAPSHOT_HISTORY_SEARCH.md).

```text
d2l snapshot history sept.json oct.json nov.json
d2l snapshot history sept.json oct.json nov.json --course 101 --source assignments --format markdown
```

## Inputs and limits

* 2 to 20 explicitly named files, counted before any file is read (`exit 2` otherwise). No directory is
  scanned, nothing is discovered automatically, and nothing is written unless you pass `--output` (the existing
  exclusive, no-overwrite report export).
* Every file goes through the unchanged bounded `snapshot compare` loader: regular non-link file, at most
  5 MiB, UTF-8 (UTF-16 is refused with a hint), strict JSON, schema version 1, at most 100 courses and 50,000
  records per file, records must belong to their course.
* Aggregate bounds: at most 64 MiB of input files and 400,000 records in total (`aggregate_too_large`).
* Memory: a first pass validates each file and keeps only its timestamp; the second pass reloads files two at a
  time. A file that changed between the passes is refused (`file_changed`) instead of mixing data.
* Failures are `cannot build history: <code>` (exit 1) with, where known, the 1-based **input position** - never
  a path, file content or parser message.

| Option | Meaning |
| --- | --- |
| `--course ID` | Numeric course id to keep (repeatable, at most 20, each at most once). Narrows the existing comparison locally, including course-level presence events. |
| `--source S` | `assignments`, `grades` or `announcements` (repeatable). Default all three. |
| `--format text\|markdown`, `--json`, `--output PATH` | Human report, the versioned JSON, and the secure export. `--json` cannot be combined with `--format markdown`. |

All options are validated before any file is read.

## Ordering

The order comes only from each file's validated `generated_at` instant (an ISO 8601 timestamp **with** a UTC
offset; offsets are honoured, so `09:00+10:00` precedes `00:30+00:00` of the same date). File names and the
order you typed are ignored (`supplied_position` records the latter). A missing offset or unparsable value is
`invalid_timestamp`; two files with the same instant - including the same file twice - are refused as
`duplicate_timestamp` rather than ordered arbitrarily.

## What a transition means

N snapshots give N-1 transitions, one per consecutive pair. Each carries its own evidence and nothing is
inferred about the time between two captures. Statuses are the comparison engine's, unchanged:
`changed`, `newly_observed`, `not_observed`, `unknown_due_to_incomplete_source`, `ambiguous` and the
source-level `unsupported`/incomplete states.

* A record missing from a newer snapshot is `not_observed` only when **both** saves carry the strongest
  coverage evidence the snapshot can provide; otherwise it is `unknown_due_to_incomplete_source` and is **not**
  counted as a difference. History never turns repeated uncertainty into a deletion claim.
* Assignments and announcements are matched by their course-scoped provider id. Grade items have no provider
  identity: a label is compared only when it appears exactly once on each side; repeated labels are
  `ambiguous` and never compared by value. A changed displayed grade is a change in the saved display string,
  not an official grade; nothing is averaged or calculated.
* Nothing says an assignment was submitted, completed, late, overdue or deleted, and announcements are never
  read/unread. Due dates are provider-displayed wall-clock values without a verified timezone.
* Failed sources, sources not requested on either side, and unmatched courses are reported as such, never
  as empty.

## Origin (provenance) limitation

Snapshot schema v1 contains **no provider-origin identifier**. Matching course ids therefore do not prove the
files describe the same Brightspace origin (course ids are only meaningful within one origin). The report
always says so (`origin_verified: false`, `origin_note`); supply only snapshots you know came from the same
institution. The schema is unchanged and no origin is looked up.

## Counting

The text and JSON separate:

* **change events** - per-transition counts, summed over transitions; one record changing twice is two events;
* **unique records with an observed change** - distinct (course, record key) pairs per source with a
  `changed`, `newly_observed` or `not_observed` event; a grade label is a key, not an identity. If a
  transition's change list was truncated (`changes_omitted > 0`) the unique count covers the listed changes
  only and `unique_counts_cover_listed_changes_only` is true;
* **incomparable source events** - source comparisons that could not be made.

## Privacy

Output contains record titles/labels and field *names*, never grade values, announcement bodies, detail
references or URLs; saved text is sanitized to bounded single lines, URL text is removed, control and bidi
characters are stripped and Markdown is escaped. Files are read-only inputs: they are never modified.
The command makes no network request, opens no Credential Manager entry, loads no configuration or browser
session and builds no provider service (tests poison all of them).

## JSON (`snapshot_history`, `schema_version` 1)

`kind`, `offline: true`, `origin_verified: false`, `origin_note`, `evidence_note`,
`filters` (`courses` list or `null`, `sources`), `snapshot_count`,
`snapshots[]` in chronological order (`order`, `supplied_position`, `generated_at`, `partial`,
`requested_sources`, `course_count`), `period` (`oldest_generated_at`, `newest_generated_at`),
`transition_count`, `transitions[]`, `summary`, `has_uncertainty`.

Each transition: `index`, `old`/`new` (snapshot metadata), `differences_observed`, `by_status`, `by_source`
(per source counts of every status), `courses_affected_count` and `courses_affected` (at most 20 labels),
`incomparable_source_count` and `incomparable_sources[]` (at most 20: `course`, `source`, `reason`),
`contains_uncertainty`, `changes[]` (at most 200 value-free events: `course` `{id, code}`, `source` or `null`
for a course-level event, `status`, `presence` (`both`, `only_in_newer`, `only_in_older`), `key`, `label`,
`fields` names) and `changes_omitted`.

`summary`: `change_events` and `change_events_by_source` (status counts), `unique_records_with_observed_changes`
(per source), `unique_counts_cover_listed_changes_only`, `incomparable_source_events`, `counting_note`.
`has_uncertainty` is true when any transition has an incomparable, ambiguous, unproven-missing or
not-observed result. Existing `snapshot_comparison` and `snapshot_inspection` envelopes are unchanged.

## Limits

A saved snapshot is only as complete as the read that produced it, and two snapshots are not a continuous
record: changes between captures, intermediate states, deletions and edits that reverted are invisible. The
tool cannot verify that files are authentic, unedited or from one origin. Exports are academic records;
store them accordingly.
