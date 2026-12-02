# Cross-course academic views

Saved-snapshot packet building and workflow readiness are entirely offline;
see [STUDENT_PACKET.md](STUDENT_PACKET.md) and
[STUDENT_WORKFLOWS.md](STUDENT_WORKFLOWS.md). The live views below still use
the existing read-only provider services.

Read-only commands present data the existing services already return, across
several courses at once. They add **no provider route**, no file retrieval, no
cache, no background work, and no write. Each is one `SnapshotService`
invocation: one course-list read, then one existing read per selected course and
source. The existing `snapshot` and `overview` contracts are unchanged. All
example values are fictional.

| Command | Source reads per course | Evidence class |
| --- | --- | --- |
| `d2l grades overview` | grades | Implemented, offline-tested; provider behavior as for `grades list` |
| `d2l assignments dashboard` | assignments | Implemented, offline-tested; provider behavior as for `assignments list` |
| `d2l assignments plan` | assignments | Implemented, offline-tested; same single read per course as the dashboard |
| `d2l announcements overview` | announcements | Implemented, offline-tested; provider behavior as for `announcements list` |
| `d2l student overview` | assignments, grades, announcements | Implemented, offline-tested |
| `d2l student briefing` | assignments, grades, announcements | Implemented, offline-tested; selected records from the same snapshot |

None of these has been run against a live provider. Offline tests do not raise
the evidence class of the underlying readers.

## Shared options

```text
--json                  versioned JSON envelope on stdout
--format text|markdown  human report (default text); cannot be combined with --json
--course QUERY          repeatable; id, code or name resolved by the existing course resolver
--max-courses N         1-20, default 10
--all-courses           include inactive accessible courses (ignored when --course is given:
                        the resolver only returns active, accessible courses)
```

All options are validated before credentials or the network are touched
(exit 2). `--course` queries use the same deterministic resolver as
`courses resolve`: an unknown, inactive, inaccessible or **ambiguous** query
fails with exit 1 after the single course-list read and **before any per-course
read**; nothing is silently picked. More than `--max-courses` selected courses
also fails before per-course reads.

A text or Markdown `assignments dashboard` with no items says, when any selected course failed to read,
that the answer is incomplete (it names how many courses were read and how many failed) instead of
"No assignments to show."; a failed read is never presented as an empty course. JSON is unchanged.

The text and Markdown dashboard also states, for the rows it shows, how many have a recognized displayed
due date and how many have none, and, when a local filter hides every observed assignment, says how many
were hidden instead of "No assignments to show." These lines are derived from fields already in the JSON
(`due_date_recognized`, `observed_assignment_count`, `filters`) and add no field. Due dates stay
timezone-naive wall-clock values (the model refuses an asserted timezone); no overdue, late or completed
state is computed.

## Exit codes and streams

* stdout carries only the report or JSON object.
* Warnings and errors go to stderr.
* `0` – at least one selected source read succeeded, or no course was selected.
  If some reads failed the envelope has `partial: true` and stderr carries a
  warning.
* `1` – authentication/provider/selection error, or **every** selected read failed.
* `2` – invalid options.

A failed read is never rendered as an empty list: it has `source.status:
"failed"`, a null count, and an empty record array. A successful read with zero
rows has `status: "success"` and count `0`; even then, provider totals are
unverified.

## Local filters and limits

These options narrow what is *displayed* from the records the single snapshot read
already returned. They add no provider request, never change `partial` or any
source completeness, and never change the observed counts. They are validated
before credentials or the network are touched (exit 2).

| Option | Commands | Meaning |
| --- | --- | --- |
| `--search TEXT` | grades, assignments, announcements | Case-insensitive, Unicode-compatibility-folded substring (1-100 printable characters). Grades match the label, assignments the name, announcements the title or full body. |
| `--source-status any\|success\|failed` | grades, assignments, announcements | Show only courses whose source read has that status. A failed course is hidden only on request, and `partial` stays true. |
| `--items-per-course N` | grades (1-100), announcements | Rows shown per course, applied after `--search`. |
| `--limit N` | assignments dashboard (1-500) | Assignments shown overall, applied after search, `--due-date` and `--sort`. |
| `--sort name` | assignments dashboard | Case-folded name order; duplicates keep course-id then provider position. |

With none of the new options the JSON is exactly the earlier v1 shape. When any
filter or limit is used, these **optional, additive** keys appear (consumers must
ignore unknown keys): top-level `filters` (`search_applied`, `source_status`,
`courses_hidden_by_source_status`, `counts_note`, plus `items_per_course_limit` for
grades and `matched_item_count` / `limit` for assignments), per-course
`matched_grade_item_count` / `matched_announcement_count` (null when the source
failed), and `omitted_by_item_limit`. `index` stays the **unfiltered** provider
position, so a filtered row can still be located; the search text itself is never
echoed in the output. `observed_*` counts remain the unfiltered totals, so
"5 shown of 30 observed" is always distinguishable from "the source had 5". A
`--search` with no match reports `0 of N`, which is different from a failed read.

Each view also accepts `--output PATH` to write a new local file instead of
printing; see [REPORT_EXPORT.md](REPORT_EXPORT.md).

## Common envelope fields

| Field | Meaning |
| --- | --- |
| `schema_version` | `1`. Reject unknown versions. |
| `kind` | `grades_overview`, `assignments_dashboard`, `announcements_overview`, `student_overview`, `student_briefing` (and `assignments_plan` as described below) |
| `generated_at` | UTC time the in-memory result was assembled (not a provider time) |
| `partial` | at least one selected course read of a relevant source failed |
| `provider_totals_verified` | always `false` |
| `course_count` | selected courses |
| `courses[].course` | `{id, code, name}` |
| `courses[].source` | `{status: success|failed, completeness, error_code}`; `error_code` is a stable class name, never a provider message |

Courses are ordered by numeric-ID string order (existing snapshot behavior).

*Compatibility decision (Session XI):* this order is part of the documented contract and of the JSON
`courses` array, so ids such as `1, 10, 2` sort as text. It is unchanged. Brightspace org-unit ids are
normally the same length, where text and numeric order agree, so a numeric order would help little and
would silently reorder existing JSON for scripts and agents. A test freezes the current order; an opt-in
ordering would need its own compatibility review.
Within a course, records keep **provider order**; rows are never collapsed.

## `grades overview`

Adds `official_final_grade_calculated: false` and
`item_identity: "positional_provider_order"`. Each course has
`grade_item_count` (null on failure) and `grade_items[]` with `index`
(position in the provider listing), `label`, `displayed_points`,
`displayed_grade`, `displayed_weight`, `feedback_availability`. Blank cells are
`null`, never zero. Grade rows have no provider identity, so identical rows are
all retained and `index` is positional only. No average, percentage, or final
grade is computed.

## `assignments dashboard`

Extra options: `--sort provider|due` (default `provider`) and
`--due-date any|recognized|unrecognized`.

`items[]` is flattened across courses with `course`, `index`, `id`, `name`,
`due_date` (ISO 8601 without offset, or null), `due_date_recognized`,
`submission_status`, `score` (all provider display strings). `courses[]` adds
`observed_row_count`, `page_size_ceiling` and `assignment_count`.
`observed_assignment_count` is the unfiltered total; `returned_item_count` is
after `--due-date`.

* `due_date` is the provider's displayed wall-clock time with no verified
  timezone. `null` means none was **recognized**; it is never labeled
  "no deadline".
* No overdue, due-today, or completed classification is made.
* `--sort due` orders recognized dates ascending; ties and unrecognized dates
  keep course/provider order, with unrecognized dates last.

## `student briefing`

`d2l student briefing` reads the same `SnapshotService` sources as `student overview` with the same
course selection and source selection. It adds no provider call: one course-list read and one existing
read per selected course and requested source. Unlike the count-only `student overview`, it shows a
bounded selection of **individual** records. Unlike `assignments plan`, it includes grade-item labels
and announcement titles; unlike `academic search`, it needs no query and does not search bodies.

```text
d2l student briefing --course BIO200 --source assignments --source grades
d2l student briefing --items-per-course 8 --show-grades --format markdown --output briefing.md
```

`--items-per-course N` defaults to 5 and accepts 1-100. It applies independently to each requested
source and course. Assignments with recognized displayed dates are selected in wall-clock order,
followed by records without a recognized date; equal dates keep provider order. Grades and
announcements retain provider order. Duplicate names and labels remain separate records.
`--show-grades` explicitly includes displayed grade and points strings; otherwise only grade labels
are shown. There is no grade calculation. Announcement bodies, detail links and read state are never
included. Text and Markdown use the existing sanitizer and Markdown/HTML escaping.

The v1 `student_briefing` JSON envelope has `generated_at`, `requested_sources`, `course_count`,
`items_per_course`, `grade_values_requested`, `partial`, `incomplete_evidence`,
`provider_totals_verified: false`, and explicit `date_note`, `grade_note`, and `announcement_note`.
Each `courses[]` entry has sanitized `course` (`id`, `code`, `name`) and all three `sources` keys.
Each source has `status` (`success`, `failed`, `not_requested`), `completeness`, `error_code`,
`observed_count`, `returned_count`, `omitted_by_limit`, and `records[]`. Failed and unrequested
sources have a null observed count and no records; a successful empty read has observed count zero.
The assignments source also has `recognized_due_date_count` and `unrecognized_due_date_count`
over all observed assignments (null on failed or unrequested reads), so dates outside the display
limit remain visible as an observed count.
Records carry saved provider position (`index`); assignments additionally have `id`, `name`,
`due_date`, `due_date_recognized`, `submission_status`; grades have `label`, `displayed_grade`,
`displayed_points`; announcements have `id`, `title`. Grade value fields are null unless requested.
`incomplete_evidence` is true if any requested read failed or any successful source has unknown
completeness. All counts are observed, not provider totals. Existing envelopes are unchanged.

Due dates are provider-displayed timezone-naive wall-clock values, never compared with the system
clock; null means no date was recognized, not that no deadline exists. The command makes no due
today, overdue, late or completion claims. Grade rows have no verified stable identity, and no
average, GPA or final grade is calculated. Announcement order is listing order, with no verified
read or publication recency state. Source errors are stable classes without provider messages.
Partial reads preserve successful results with exit 0 and a warning; all requested reads failing
exit 1. `--output` uses the shared exclusive exporter and does not create a report on total failure.

## `student overview` focused reports

`d2l student overview` reads all three sources for each selected course by default. For a focused report
use `--course` (repeatable, id, code or name) and `--source assignments|grades|announcements`
(repeatable, each at most once; invalid values exit 2 before credentials):

```text
d2l student overview --course BIO200 --source assignments --source grades
```

Only the requested sources are read (one existing read per selected course and requested source, plus the
single course-list read), and a failure in a source you did not request cannot mark the report partial.
Counts are observed record counts, never provider totals; no average, final grade, pass/fail, "new" or
"unread" is derived.

When a subset is chosen the JSON gains `requested_sources` (canonical order) and the counts of unrequested
sources are `null` in `totals` and per course (a successful read with no records is `0`; a failed read is
`null` with a `failed` per-source status; an unrequested source has no `sources` entry). Text and Markdown
print `Not requested (not read, not zero)` and `<source>: not requested`. Naming all three sources, or none,
produces the original envelope with no `requested_sources` key.

## `assignments plan`

A planning-oriented regrouping of the same assignment records the dashboard reads (one assignments read
per selected course; no new request, route or credential use). Options: `--group-by date|course`
(default `date`), `--due-date any|recognized|unrecognized`, `--search`, `--source-status`, `--limit N`
(1-500), `--course`, `--max-courses`, `--all-courses`, `--format text|markdown`, `--json`, `--output`.
All options are validated before credentials or the network.

```text
Assignment plan (displayed due dates)
Showing 5 of 5 observed assignment(s); grouped by date; due-date filter: any.
Of the 5 shown: 4 with a recognized displayed due date on 2 distinct date(s), 1 with none.

2026-12-01 (3 assignment(s))
- BIO200 | Lab | displayed due: 2026-12-01T08:00:00 | status: unknown | score: unknown
...
Date not recognized (1)
- ART100 | Undated project | status: unknown | score: unknown
```

Date semantics: a due date is a provider-displayed, timezone-naive wall-clock value. It is grouped by its
displayed calendar date only and is **never compared with the system clock**, so the plan never says due
today, due tomorrow, overdue, late or shows a countdown. A missing date is "date not recognized", not "no
deadline". Within a date, items order by displayed time, then course order, then provider position
(duplicate names are kept).

`--limit` keeps the earliest displayed dates first, then unrecognized dates, in both groupings.
A failed course read is listed as failed (not as empty), successful courses are kept, and `partial` is true;
if every read fails the exit code is 1 as for the other views.

JSON `kind` is `assignments_plan` (`schema_version` 1) with the common header plus `group_by`,
`due_date_filter`, `observed_assignment_count`, `matched_item_count`, `shown_item_count`, `omitted_by_limit`,
`recognized_due_date_count`, `unrecognized_due_date_count`, `distinct_displayed_date_count`, `due_date_note`
and `courses[]` (source status, `observed_row_count`, `assignment_count`, `shown_item_count`).
With `--group-by date`: `groups[]` = `{displayed_date, item_count, items[]}` ascending, plus
`unrecognized_items[]`. With `--group-by course`: `groups[]` = `{course, source, date_groups[],
unrecognized_items[]}` in course order. Items use the dashboard item fields. A `filters` block appears
only when a local filter or limit is used. Existing dashboard output is unchanged.

With `--group-by course`, each successfully read course also gets a workload line (text and Markdown)
and `groups[]` entries gain `shown_item_count`, `recognized_due_date_count`,
`unrecognized_due_date_count` and `distinct_displayed_date_count` (additive; `--group-by date` JSON is
unchanged). The counts cover only the rows shown after filters and `--limit`; a course whose read failed has
no workload line and is listed as failed, never as empty.

`--summary` (text and Markdown only; `--json` is refused with exit 2) prints a one-line-per-course digest for
plans over many courses - rows shown, rows with a recognized displayed due date and on how many distinct dates,
rows with none, the displayed date range (`2026-12-01 to 2026-12-09`, a label for wall-clock dates, not a
deadline window) and the saved completeness - plus the same totals line, `partial` result and date caveat.
Course grouping is implied; the filters, `--limit` and `--output` apply unchanged, a course whose read failed is
listed as failed rather than empty, and no extra provider read is made.

A one-course plan is `d2l assignments plan --course BIO200 --group-by course`. `--output PATH` exports the
same report through the shared exclusive exporter (no overwrite, extension must match the format, no UNC or
device names, no link parents, bounded UTF-8, validated before credentials or any provider read, no file when
every read failed, a partial report is exported marked partial). The exported text equals what would have
been printed. Calendar events are not combined with these dates: assignment dates are timezone-naive
displayed values, and mixing them with UTC calendar instants needs verified timezone evidence this CLI does
not have.

## `academic search`

`d2l academic search --query TEXT` is a read-only discovery command over records the existing readers
already return. It is not one of the four overview views and has its own envelope (`kind` `academic_search`,
`schema_version` 1).

| Option | Meaning |
| --- | --- |
| `--query` | Required, 1-100 printable characters, case-insensitive and Unicode-compatibility-folded; never echoed. |
| `--source` | `assignments`, `grades`, `announcements` or `content`, repeatable, each at most once. **Default: assignments, grades and announcements.** `content` is opt-in because it adds one table-of-contents read per selected course. |
| `--course`, `--max-courses`, `--all-courses` | Same bounded course selection as the other views. |
| `--limit` | 1-200, default 50. Bounds output only; `matched_count` reports every match. |
| `--group-by` | Optional `course` or `source`. `source` arranges the text/Markdown report by source: each section shows courses read ok and failed, the saved completeness, the per-course failures, and every match with its course code. With either value the JSON gains `group_by` and `groups[]` (per course: `course`, `matched_count`, `returned_count`; per source: `source`, `matched_count`, `returned_count`, `courses_succeeded`, `courses_failed`, `completeness[]`). `results[]` keeps its canonical order, so grouping never changes which matches are returned or the `--limit` cut. Without `--group-by` the output is unchanged. |
| `--title-only` | Do not match announcement bodies (assignments, grades and content already match titles only). JSON gains `title_only: true`. |
| `--format`, `--json`, `--output` | Text or Markdown, the JSON envelope, and the existing exclusive report export. |

Validation runs before configuration, credentials or the network (exit 2). Matching targets the assignment
name, the grade-item label, the announcement title or body, and visible content-node titles (a parent
module's title does not match its topics). An announcement hit says only `matched in title`, `body` or
both; the body is never printed. No detail reference, URL, feedback or attachment is requested or exposed.

Reads: one course-list invocation plus one existing read per selected course and requested source (the
three snapshot sources share one snapshot; `content` uses the existing content-tree reader once per course;
content-only needs just the course list). Each source is read at most once per course.
`service_calls` counts service invocations, not HTTP requests.

Results are ordered by course id, then source (assignments, grades, announcements, content), then provider
order. JSON fields: the common header (`partial`, `provider_totals_verified: false`), `requested_sources`,
`default_sources_used`, `not_requested_sources`, `service_calls`, `matched_count`, `returned_count`,
`omitted_by_limit`, `courses[]` (per-source `status`, `completeness`, `error_code`, `observed_count`,
`matched_count`) and `results[]` (`course`, `source`, sanitized `title`, `context`, `reference`
`{kind, value}` and `matched_in`). `reference.kind` is `assignment_id`, `announcement_id`, `content_id` or
`position`; a grade item has **no** provider identity, so its `position` is only its provider-order index
in that read and is never a durable id.

A failed source is `failed` with a fixed error code, not empty; any failure sets `partial` and exits 0 with a
warning; if every requested read fails the exit code is 1 and no `--output` file is written. A result with
no matches says it does not prove the item is absent. Experimental calendar, quiz and discussion readers are
deliberately not part of this search.

## `announcements overview`

Extra option: `--items-per-course N` (1-100, default 25).

Adds `items_per_course_limit`, `ordering: "course_id_then_provider_order"` and
`chronological_order_verified: false`. The listing carries no verified
timestamp, so the feed is **not** newest-first. Each course has
`observed_announcement_count`, `omitted_by_item_limit`, and `announcements[]`
with `index`, `announcement_id`, sanitized `title`, `body_preview` (single line,
at most 300 characters) and `body_preview_truncated`. The provider
`detail_reference` is deliberately not exposed, no detail page is followed, and
nothing is marked read.

## `student overview`

Adds `counts_are_observed_only: true`, per-source `sources.<name>.courses_succeeded`
/ `courses_failed`, per-course observed counts (null where that source failed),
and `totals`. Totals sum only successful sources and are **observed counts, not
provider totals**. It reuses the snapshot read set, so no duplicate calls occur
(`1 + sources x courses` service invocations).

## Human output safety

`student review` is the offline companion to the live views. It presents selected
individual records from an explicitly named saved snapshot, and optionally observed
changes from an earlier one. It reuses the bounded snapshot loader and comparison
engine, and has no provider request set. Unlike `student overview`, it is not
count-only; unlike `assignments plan`, it includes grade labels and announcement
titles; unlike `academic search`, it requires no query. Its contract and evidence
limits are in [STUDENT_REVIEW.md](STUDENT_REVIEW.md).

Text and Markdown output treat provider text as untrusted: ANSI/OSC/control
characters are stripped, text is flattened to one line, bounded, URL-like tokens
are replaced with `[URL omitted]`, and Markdown output additionally escapes
Markdown and HTML. Rendering never contacts the provider. JSON retains
provider strings as returned by the normalized models (announcement titles and
previews are additionally sanitized); machine consumers must still treat all
strings as data, never instructions.

## Not provided (evidence-gated)

Official final grades or course averages, grade feedback text, assignment
details, overdue/due-soon/completed classification, announcement timestamps or
unread counts, and any file download.
