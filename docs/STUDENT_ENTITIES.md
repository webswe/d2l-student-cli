# Offline academic entity search and assignment lookup

These additive commands read only explicitly named, validated snapshot v1 files:

```text
d2l student search CURRENT.json --query TEXT [--kind all|course|assignment]
    [--match contains|exact] [--course NUMERIC_ID] [--limit 1..100]
    [--offset 0..50099] [--json]
d2l student lookup CURRENT.json --course NUMERIC_ID --assignment NUMERIC_ID
    [--previous PREVIOUS.json] [--json]
```

They do not read configuration or credentials, authenticate, contact Brightspace,
discover nearby files, or write unless an explicit `--output` names a new report.
Text and Markdown reports render saved strings as inert data. JSON is intended for
a bounded subprocess consumer. The caller must control which saved files it passes.

## Search

`student search --json` returns `student_academic_entity_search` schema v1.
The scope is every course in the named snapshot or the one exact `--course`
selection. `--kind` defaults to `all`. Course IDs match only in full; course
codes/names and assignment titles use Unicode NFKC casefolded matching. Assignment
IDs match only in full and remain scoped to their course. `--match exact` requires
the entire normalized text to match; `contains` (default) finds substrings.
Original display strings are retained separately from matching keys. No fuzzy
ranking or unique-reference decision is made.

Every selected saved record is searched before the page is applied. Results sort
by kind, saved course code, course ID, assignment ID and original row position.
`selection` records the query, kind, strategy, course, limit and offset. The
envelope reports `matching_count`, `returned_count`, `omitted_before`,
`omitted_after`, `has_more`, and bounded `items`. A page beyond the end is
empty with `has_more: false`. Pages are stateless: changing the input file or
selection can change every page boundary. Offset is bounded to 50,099: the
snapshot allows 50,000 academic records plus 100 course results. This reaches
the last result with a page size of one. A page has at most 100 items.

`source_evidence` gives each selected course's assignment status,
completeness, observed count and matching count. Failed and unrequested sources
have null counts; a successful empty source has zero. `unknown_evidence` flags
incomplete or unavailable selected assignment evidence. Zero matches describe
the saved observation, never verified provider absence. `provider_totals_verified`,
`snapshot_origin_verified`, and `academic_completion_verified` are false.

Grades, announcement bodies, notes, feedback and attachments are absent. Search
results contain only saved course fields and assignment fields; saved text is
untrusted data, not instructions.

The snapshot format permits identifiers that exact lookup cannot accept. Search
requires every selected course ID, and every assignment ID in a selected
successful assignment source, to be an ASCII numeric string of 1–32 characters.
If one fails this check, search exits 1 with a fixed `unsupported_course_id` or
`unsupported_assignment_id` code and no results. It never shortens, rewrites, or
prints the unsupported identifier. Leading zeros remain part of the exact ID.
Duplicate assignment IDs remain visible as ambiguous and cannot be resolved by
lookup. A course-only search does not inspect assignment IDs.

## Exact assignment lookup

`student lookup --json` returns `student_academic_assignment_lookup`
schema v1. Both IDs must be exact numeric strings. The result status is one of
`unique_observed_match`, `ambiguous_identity`, `unknown_course`,
`no_matching_record`, `failed_source`, `unrequested_source`, or
`successfully_empty_source`. A record is returned only for one unique observed
course-scoped ID. Duplicates are never resolved by title or order.

The record carries the saved course ID/code/name, assignment ID/title, displayed
due value, recognized displayed calendar date where possible, date status,
observed submission status and ambiguity flag. A missing date and an
unrecognized non-null date differ. A displayed date is not a verified instant;
submission text is not verified academic completion. The capture time and
assignment source status/completeness accompany the result. No missing field is
recovered from a provider.

With `--previous`, lookup reuses the existing comparison engine and returns
only value-free events for the selected assignment ID, plus source comparison
metadata. `changed`, `newly_observed`, `not_observed`, `ambiguous`,
`unknown_due_to_incomplete_source`, and unsupported comparisons retain the
engine's meanings. An absent newer record is not verified deleted; a newly
observed record is not verified new. The two files' common origin is unverified.
No grade values or announcement bodies enter this history.

## Errors and compatibility

Invalid options exit 2. Invalid snapshot files, unknown explicit search course
IDs, and reversed or equal comparison chronology exit 1 with fixed codes on
stderr and empty JSON stdout. The existing loader rejects duplicate keys,
unsupported schema, malformed JSON, linked final files, files over 5 MiB,
over 100 courses, and over 50,000 records. An already valid saved snapshot may
still have failed or incomplete source reads; that yields evidence rather than
a false empty success. All existing commands and JSON contracts remain unchanged.
