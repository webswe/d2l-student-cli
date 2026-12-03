# Offline snapshot comparison

```text
d2l snapshot compare OLD.json NEW.json [--json]
```

Compares two files you saved earlier with `d2l snapshot --json --output ...`
(or a shell redirect). It is **fully offline**: it loads no configuration,
credentials or session, makes no network request, reads only the two named
files, and writes nothing. All example values are fictional.

Both inputs must be `snapshot --json` documents with `schema_version` `1`. Other
envelopes (for example `grades overview --json`) and other versions are rejected.

## Input limits and failures

| Limit | Value |
| --- | --- |
| File size | 5 MiB each |
| Records (assignments + grade items + announcements) | 50 000 per file |
| Courses | 100 per file |

The input must be a regular file (not a symlink, directory or device), UTF-8
(a UTF-8 byte-order mark is accepted). Windows PowerShell 5.1's `>` redirection
writes UTF-16; that is refused with `unsupported_encoding_utf16`, so prefer
`d2l snapshot --json --output snap.json`.
Duplicate JSON keys at any depth are refused as `malformed_json`; a later key
cannot silently replace an earlier saved value.

Failures exit `1` with `error: cannot compare: <code>` on stderr and nothing on
stdout. The code is one of `file_unreadable`, `not_a_regular_file`,
`file_too_large`, `unsupported_encoding_utf16`, `invalid_encoding`,
`malformed_json`, `unsupported_schema`, `invalid_structure`, `too_many_records`.
The message never contains a path, file content, or parser text. Missing
arguments exit `2`.

## What "same record" means

| Source | Identity | Compared fields |
| --- | --- | --- |
| assignments | provider `id` | `name`, `due_date`, `submission_status`, `score` |
| announcements | provider `announcement_id` | `title`; `body` is reported only as *changed*, never printed |
| grades | the `label`, **only when it occurs exactly once on both sides** | `displayed_grade`, `displayed_points`, `displayed_weight` |

Courses are matched by course `id`. Records inside a course present in only one
export are not compared.

## Statuses

| Status | Meaning |
| --- | --- |
| `changed` | Identity matched on both sides and at least one compared field differs. A change from `null` to a value is a change. |
| `newly_observed` | Present in the newer export only. If the older read did not prove complete coverage a `note` says the record may have pre-existed. |
| `not_observed` | Missing from the newer export **and** both exports carry `below_page_size_boundary` completeness for that source (the strongest evidence a snapshot can hold). It still does not mean deleted. |
| `unknown_due_to_incomplete_source` | A record is missing but coverage is not proven complete; or a whole source failed in either export (a failed source is never treated as empty). |
| `ambiguous` | The identity repeats on a side (duplicate grade labels, repeated assignment or announcement id). No value comparison is made; the counts per side are reported. |
| `unsupported` | A source was not requested in an export, so it cannot be compared. |

Grade labels and assignment ids that merely moved position are not changes.
A renamed grade item appears as one removed and one newly observed row.
A changed *displayed* grade is not an official final-grade change.

## Text output

A header (both export times and partial flags), a summary line with the six
counters, the evidence notes, then per course a line per source
(`compared; N unchanged`, or the reason it was not comparable) and one
`[status] source: label; detail` line per change. At most 500 change lines are
printed; the remainder is counted and `--json` carries all of them.

## Concise summary (`--summary`)

`d2l snapshot compare OLD.json NEW.json --summary` prints a short digest instead of every change. It is
derived from the same comparison result (no extra comparison logic), reads only the two named files, never
contacts Brightspace, opens Credential Manager or a browser, and writes nothing. It cannot be combined with
`--json` (exit 2, before any file is read); default text and JSON are unchanged.

```text
Snapshot comparison summary (offline; two saved exports)
old: generated 2026-01-01T00:00:00+00:00; partial=false; 2 course(s)
new: generated 2026-01-08T00:00:00+00:00; partial=false; 2 course(s)
Differences observed: 2 (changed 1, newly observed 1, not observed in newer 0).
  assignments: 1 changed
  announcements: 1 newly observed
Courses affected (1): 101 FIC101
Could not be compared (1 source comparison(s)):
  102 FIC102 grades: source_failed
Uncertainty: yes - some sources failed, were not requested, or lack complete-coverage evidence; ...
```

It shows counts by status and source, the affected courses (at most 20 listed), every source comparison that
could not be made (failed or unrequested sources), repeated-identity items it did not compare by value, and
records missing from the newer export without boundary evidence ("not provably removed", never counted as a
difference or as deletion). It never repeats record values, so it cannot leak a grade string, and displayed
grade strings are explicitly not official grade calculations. "Differences observed: 0" means none were found
in the sources that could be compared; it is not a verified provider history.

## JSON schema (comparison v1)

```json
{
  "schema_version": 1,
  "kind": "snapshot_comparison",
  "old": {"generated_at": "...", "partial": false, "requested_sources": ["assignments"], "course_count": 1},
  "new": {"generated_at": "...", "partial": false, "requested_sources": ["assignments"], "course_count": 1},
  "evidence_notes": ["..."],
  "summary": {"changed": 1, "newly_observed": 0, "not_observed": 0,
              "ambiguous": 0, "unknown_due_to_incomplete_source": 0, "unsupported": 0},
  "courses": [
    {
      "course": {"id": "101", "code": "FICT101", "name": "Fictional Studies"},
      "presence": "both",
      "sources": {
        "assignments": {"comparison": "compared", "old_status": "success", "new_status": "success",
                        "old_completeness": "unknown", "new_completeness": "unknown",
                        "old_record_count": 2, "new_record_count": 2, "unchanged_count": 1}
      },
      "changes": [
        {"source": "assignments", "status": "changed", "key": {"id": "10"}, "label": "Essay 1",
         "fields": [{"field": "due_date", "old": "2026-02-01T09:00:00", "new": "2026-02-03T09:00:00"}]}
      ]
    }
  ]
}
```

* `sources.<name>.comparison` is `compared`, `unknown_due_to_incomplete_source`
  (with `reason: "source_failed"`) or `unsupported`. The record counts and
  `unchanged_count` appear only when `compared`.
* A course present in one export only has `presence` `only_in_older` or
  `only_in_newer`, status `not_observed` / `newly_observed`, a `note` that course
  selection may differ, and no per-record changes. The summary counts it once.
* `summary` counts course-level and record-level statuses plus source-level
  `unknown_due_to_incomplete_source` / `unsupported` entries.
* Strings are sanitized (terminal controls removed) and truncated to 200
  characters. `detail_reference` and announcement bodies are never emitted.
* Output order is deterministic: courses by id string, records by identity.
  `schema_version` increments only for incompatible changes; ignore unknown keys.

## Limits of this tool

`d2l student review CURRENT.json --previous PREVIOUS.json` uses this comparison
engine and summary to produce a bounded academic review. Its change list reports
field names without old/new values, even with `--show-grades`. It requires
strictly chronological, timezone-aware capture timestamps and always states
that same-origin continuity is unverified. See [STUDENT_REVIEW.md](STUDENT_REVIEW.md).

For more than two saved snapshots, `d2l snapshot history` runs this comparison over each consecutive pair
(see [SNAPSHOT_HISTORY.md](SNAPSHOT_HISTORY.md)); it reuses these statuses and rules unchanged.

It compares what two snapshots *displayed*. It cannot tell whether an
assignment was completed, whether a grade is final, or whether the provider
removed a record. Dates are provider-displayed wall-clock values with no
verified timezone. Exports are academic records: store them accordingly.
