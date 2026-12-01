# Offline snapshot history search

`d2l snapshot history-search FILE1.json FILE2.json [...] --query TEXT` finds assignments, grade items and
announcements across **several saved snapshots**, shows which captures contain each record, and points to the
existing [`snapshot timeline`](SNAPSHOT_TIMELINE.md) command. It is offline and read-only, and its results
are observations of saved files, not an authoritative Brightspace record. For one file use
[`snapshot inspect --search`](SNAPSHOT_INSPECT.md); for a summary of changes use
[`snapshot history`](SNAPSHOT_HISTORY.md).

```text
d2l snapshot history-search sept.json oct.json nov.json --query research
d2l snapshot history-search sept.json oct.json --query seminar --source announcements --course 101 --json
d2l snapshot timeline sept.json oct.json nov.json --course 101 --source assignments --id 55   # follow-up
```

## Options and limits

| Option | Meaning |
| --- | --- |
| `--query` | Required, 1-100 printable characters, case-insensitive and Unicode-compatibility-folded (the same validation as the other searches). Never echoed. |
| `--course ID` | Numeric course id to keep (repeatable, at most 20, each once). |
| `--source S` | `assignments`, `grades` or `announcements` (repeatable). Default all three. |
| `--limit N` | 1-200, default 50. Bounds shown results; counts still cover every match. |
| `--format text\|markdown`, `--json`, `--output PATH` | Human report, the versioned JSON, and the existing exclusive export. |

Input handling is exactly `snapshot history`'s: 2-20 explicitly named files (counted before reading), the
unchanged bounded loader (5 MiB per file, strict UTF-8/JSON, schema v1, symlinks and devices refused), 64 MiB
and 400,000 records in total, offset-aware `generated_at` ordering, refusal of equal or naive timestamps, and a
changed-file check on every pass. Nothing is discovered automatically. Options are validated before any file
is read (exit 2); input errors are `cannot search history: <code> (input N)` (exit 1) with no path or content.
Memory stays bounded: one document at a time, and only *matched* keys are retained (at most 20,000 unique
records and 20,000 grade observations, otherwise `too_many_matches` - narrow with `--course`/`--source`).

## What is matched

* **Assignments:** the name. **Announcements:** the title or the saved body (a body-only match is reported as
  `matched in body`; the body is never printed). **Grade items:** the label.
* Only sources that were read successfully are searched; records saved under a failed or unrequested source are
  ignored.

## Identity and grouping

* Assignments and announcements are one **result per record**, identified by `(course id, provider record id)`.
  Records with different ids are never merged, even with identical titles, and a record **renamed** between
  captures keeps its identity: after the matching pass, the matched keys are looked up in every snapshot under
  any title, so `observed_in` can include snapshots where the title no longer matches (`matched_in`) and
  `names_seen` / `renamed` show the title history (at most 5 names).
* An id appearing more than once within a snapshot is listed in `ambiguous_in`.
* **Grade items have no provider identity.** Each matching grade observation is its own result (`kind:
  "observation"`) with its snapshot and saved position; labels and positions are never joined across snapshots,
  and no grade value is printed.

## Evidence for non-matches

For each record, every snapshot where it was not observed is listed in `unobserved_in` with one state:
`course_not_present`, `source_failed`, `source_not_requested`, `not_found_boundary_evidence` (read ok with the
strongest coverage evidence - still not proof of deletion) or `not_found_insufficient_evidence`. A snapshot that
does not contain a record is never evidence it did not exist in Brightspace. Each snapshot also carries a
`coverage` tally per source (read ok / failed / not requested / unknown completeness) and, with `--course`,
`courses_absent`.

## Navigation

When a record has a numeric provider id, `timeline.command` is a template such as
`d2l snapshot timeline <the same snapshot files> --course 101 --source assignments --id 55`. It contains only
validated identifiers (no file paths, credentials or URLs) and is never executed. Grade observations (and
non-numeric ids) have `timeline.available: false` with a reason.

## Origin and privacy

Snapshot schema v1 has no provider origin, so matching course ids do not prove the files share a Brightspace
origin: `origin_verified` is always `false`. Output is sanitized to bounded single lines with URL text removed
and Markdown escaped; there are no announcement bodies, grade values, detail references or raw errors. No
network, Credential Manager, configuration, browser or provider service is used (tests poison them), inputs are
never modified, and nothing is written without `--output`.

## JSON (`snapshot_history_search`, `schema_version` 1)

`kind`, `offline: true`, `origin_verified: false`, `origin_note`, `evidence_note`, `search_note`, `grade_note`
(`null` unless grades are searched), `filters` (`query_applied`, `courses` or `null`, `sources`, `limit`),
`snapshot_count`, `snapshots[]` in chronological order (`order`, `supplied_position`, `generated_at`, `partial`,
`requested_sources`, `course_count`, `coverage`, `courses_absent` or `null`), `period`, `summary`, `results[]`,
`has_uncertainty`.

`summary`: `unique_records_matched` (records with provider ids), `unique_records_by_source`,
`grade_observations_matched`, `matching_observations` (snapshot matches of records plus grade observations - not
a count of unique records), `returned_results`, `omitted_by_limit`.

`results[]` (ordered by course id, source, record id): `kind` (`record`/`observation`), `course` (`id`, `code`),
`source`, `record_id` (`null` for grades), `label` (latest title), `names_seen`, `renamed`, `observed_in`,
`matched_in`, `matched_snapshot_count`, `matched_fields` (`title`/`body`/`label`), `ambiguous_in`,
`unobserved_in[]` (`order`, `state`), `position` (grade observations only) and `timeline` (`available`,
`command`, `reason`). `has_uncertainty` is true when any non-match could not establish absence.
Existing `snapshot_history`, `snapshot_record_timeline`, `snapshot_comparison` and `snapshot_inspection`
envelopes are unchanged.
