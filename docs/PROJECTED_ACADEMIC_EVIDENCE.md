# Projected academic evidence v1

`d2l evidence` reads explicit local JSON files. It does not authenticate an
application, access configuration or credentials, contact Brightspace, or make
provider reads. The application that creates a file is responsible for account
ownership, provenance, and protecting the file. The CLI validates the document
and reports saved observations only. A zero match never proves provider-wide
absence.

This format is separate from native `snapshot --json` v1. Legacy snapshot and
student readers reject it. A projected file cannot be passed through their v1
envelopes without losing availability evidence.

## Input contract

The document has exactly `kind`, `schema_version`, `evidence_profile`,
`acquisition`, and `courses`. `kind` is `projected_academic_evidence` and
`schema_version` is integer `1`. `evidence_profile` has an application-chosen
ASCII `id` (1–80 letters, digits, dots, underscores or hyphens) and positive
integer `version`. The CLI compares these for equality; it does not establish
their authenticity.

`acquisition` has timezone-aware `started_at` and `completed_at` strings,
`requested_course_ids`, `observed_course_ids`, and `requested_sources`.
Requested course IDs are explicit; observed IDs must be a subset. Each observed
course appears once in `courses`. Source names are `assignments`, `grades`, and
`announcements`. Source observation times must fall within the acquisition
interval. A multi-read operation uses its actual start and completion times.

Each course contains:

- `course`: exact numeric `id`, and availability fields `code` and `name`.
- `sources`: one outcome for each source, with `status` (`success`, `failed`, or
  `not_requested`), `observed_at`, `completeness`, and `observed_count`.
- `assignments`, `grades`, `announcements`: observed records for each source.

A successful source has an observation time, observed integer count equal to
the number of saved records, and completeness `complete`,
`potentially_truncated`, or `unknown`. These counts describe saved records,
not provider totals. `complete` is an application-supplied coverage assertion,
not independently verified by D2L-CLI. A failed source has an outcome time, null count and
completeness, and no records. A source that was not requested has null time,
count and completeness, and no records. An operation may request a source while
leaving it unrequested for a particular course. Source success does not imply
that every field of every record was available.

Every record includes exact `course_id`. Assignments have exact numeric `id`
and availability fields `title`, `due_date`, `submission_status`, and `score`.
Grades have availability fields `label`, `displayed_grade`, and
`displayed_points`; a label is not a stable provider identity. Announcements
have exact numeric `id` and availability field `title`. Announcement bodies
are excluded. Exact IDs are ASCII decimal strings of 1–32 characters and are
never rewritten or truncated. Duplicate assignment IDs remain ambiguous.

An availability field has exactly `state` and `value`:

| State | Value | Meaning |
| --- | --- | --- |
| `observed_value` | string, at most 2,000 characters | The value was observed. |
| `observed_null` | `null` | A null was observed. |
| `unavailable` | `null` | The field was not acquired. |
| `unknown` | `null` | Availability cannot be established. |

Other combinations are invalid. A displayed assignment deadline can therefore
be observed while submission status and score are unavailable. `due_date` is
display text; recognized values are timezone-naive ISO date-times. A recognized
date establishes only its displayed calendar day. It does not establish overdue,
submission, completion or score state.

Files must be explicit regular UTF-8 JSON files, no larger than 5 MiB. Duplicate
keys and non-JSON constants are rejected. The limits are 100 courses and 50,000
total records. All string fields are bounded; reported text is sanitized and
shortened separately. Errors have fixed codes without source paths or content.

## Commands and outputs

All commands emit JSON by default; `--json` is accepted for consistency.
`--output` uses exclusive report publication. Exit code 0 means a valid query
completed, including an incompatible comparison or a lookup with no unique
record. Exit code 1 means a fixed input or file error. Typer usage errors use
exit code 2. Each output has its own `kind` and `schema_version: 1`.

| Command | Main options | Output kind |
| --- | --- | --- |
| `d2l evidence validate FILE` | `--output` | `projected_academic_validation` |
| `d2l evidence situation FILE` | repeatable `--course`, `--due-from`, `--due-to`, `--due-kind`, `--limit`, `--show-grades` | `projected_academic_situation` |
| `d2l evidence search FILE --query TEXT` | `--kind`, `--match`, `--course`, `--limit`, `--offset`, `--show-grades` | `projected_academic_search` |
| `d2l evidence lookup FILE --course ID --assignment ID` | `--show-grades` | `projected_academic_lookup` |
| `d2l evidence compare OLD NEW` | `--limit` | `projected_academic_comparison` |

Situation sorts assignments by recognized displayed date, course and exact ID,
then original position; grades and announcements sort by course and label or ID.
Each source has a separate bounded preview and matching, shown and omitted
counts. Date filters select recognized displayed calendar dates. Source outcomes
and field availability are retained. Grade values and assignment scores are
hidden unless `--show-grades` is given; their availability states remain visible.
The `scope` object separates requested, observed, missing requested, selected,
selected observed, and selected missing course IDs. `incomplete_evidence` describes
the selected query's course and source coverage; `scope.acquisition_incomplete`
describes the whole acquisition. A scoped successful course can therefore have
`incomplete_evidence: false` while an unrelated requested course is missing.
`provider_wide_absence_verified` is always false. `scope.acquisition_sources`
retains bounded per-course source outcomes even when a query selects one course
or only course identity fields. `validate` reports the same requested,
observed, and missing course IDs.

Search uses Unicode compatibility folding and case-insensitive matching for
observed course code/name and assignment title. Identifier matching is exact.
It searches all saved records before applying the page. `matching_count`,
`returned_count`, `omitted_before`, `omitted_after`, `has_more`, and
`end_of_results` describe that saved result set. Failed or incomplete source
evidence remains explicit. Search never resolves a duplicate identity.
`unknown_evidence` applies to the selected query and includes missing selected
courses, incomplete relevant sources, and unavailable course code/name or
assignment title fields. `searchable_field_not_observed_counts` counts fields
without an observed value, while `searchable_field_availability_counts`
separately counts each actual state per searchable field. Course-only search
does not depend on assignment
source outcomes. The `scope` object still reports acquisition-wide uncertainty.

Lookup distinguishes `unique_observed_match`, `ambiguous_identity`,
`unknown_course`, `requested_course_not_observed`, `no_matching_record`, `failed_source`, `unrequested_source`,
and `successfully_empty_source`. It returns the record only for a unique match.

Comparison requires equal evidence profile, requested and observed course
scope, requested source scope, and a later acquisition that starts strictly
after the earlier one completes. Incompatible inputs return `status:
"incompatible"` with fixed reasons and no events. Its initial comparison
scope is assignment fields with unique IDs observed in both captures. It emits
value-free events for observed value changes, observed value/null transitions,
availability transitions, both unavailable, and unknown availability. It
reports source failures, unrequested sources, duplicate identities, and
records not observed in both captures as uncertainty. It does not assert
deletion, provider origin, or unchanged provider values from unavailable data.
`source_evidence` gives each requested course and source its earlier and later
status, completeness, observed record count, and observation time, or null if
the course was not observed. `field_comparison_supported` and
`field_comparable` distinguish assignment field comparison from deferred grade
and announcement comparison. Individual assignment fields can be compared when
both source reads succeeded, even when broader coverage is incomplete.
Missing requested courses and incomplete coverage remain explicit uncertainty.
The `events` array prioritizes observed value changes, availability transitions,
then continuing uncertainty; each category is internally sorted by exact
course ID, assignment ID, and field. `event_category_counts` and
`event_category_omitted_by_limit` disclose saturation in each category.
`uncertainty` has its own limit and omission count. Counts describe observed
records and application supplied completeness claims, never verified provider
totals. Course and assignment IDs in comparison metadata can be sensitive;
external applications must authorize access to that metadata.

The `evidence_profile` is a compatibility key, not proof of common ownership.
External callers must establish trusted context and provenance before using
historical results. Workspace, guide, study-board and timeline support for
projected files is outside this command family.
