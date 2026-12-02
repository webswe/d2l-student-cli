# Offline student academic review

Personal actions and manually tracked progress are supported by
[offline study boards](STUDY_BOARD.md). Review output remains observational.

For a shorter cross-course synthesis, see [STUDENT_PACKET.md](STUDENT_PACKET.md).
For source readiness and command templates, see [STUDENT_WORKFLOWS.md](STUDENT_WORKFLOWS.md).

`d2l student review CURRENT.json` turns one saved `d2l snapshot --json` export into a
bounded, readable academic report. `--previous PREVIOUS.json` adds observed changes between
two saved exports. It reads only the files named on the command line. It does not load
configuration or credentials, start a browser, contact Brightspace, or modify either input.
This workflow is supported on the project's tested Python 3.11, 3.12 and 3.13 versions.

```powershell
d2l student review current.json
d2l student review current.json --previous earlier.json --format markdown --output review.md
d2l student review current.json --course 12345 --source assignments --group-by date
d2l student review current.json --show-grades --json --output review.json
```

For a fictional course, the text report begins like this:

```text
Offline student academic review

Captured: 2027-01-02T00:00:00+00:00
Courses: 1 selected of 1 saved
Sources requested when captured: assignments, grades, announcements
Counts are observed saved records, not verified provider totals.

FIC101 — Fictional Course (101)

- assignments: 1 shown of 1 observed; 0 omitted; completeness unknown
  - Essay [id 7] | displayed due: 2027-02-01T09:00:00 | displayed status: unknown
- grades: 0 shown of 0 observed; 0 omitted; completeness unknown
- announcements: not requested when captured; count unknown
```

The report starts with capture time, saved and selected course counts, sources requested
when captured, and evidence limits. Each course has assignments, grade items and
announcements. Assignment records retain their provider ID, displayed title, displayed
due date and displayed submission-status string. A null due date is described as
`date not recognized`. Dates are timezone-naive displayed wall-clock values; the command
never compares them with the current clock. Duplicate titles remain separate by ID.
Grade items show their saved position because they have no verified stable identity.
Displayed grade and points strings appear only with `--show-grades`; no grades or
standing are calculated. Announcements show saved listing titles, never bodies, detail
references, authenticated URLs, or read state.

The default is five records per source and course; `--items-per-course N` accepts 1–100.
`--source assignments|grades|announcements` and exact numeric `--course ID` are
repeatable. Sources are shown in canonical order and courses in code/id order.
`--group-by course` keeps saved provider order within each course (default);
`--group-by date` orders assignments by their displayed due-date strings, with null
dates last. Other sources keep saved order. Counts distinguish observed, matching,
shown and omitted records; source and course filters change the view, never the saved
source completeness. A successful zero-row read is 0; a failed or unrequested read
has a null observed count. Unknown or limited coverage remains explicit.

## Changes since another snapshot

The earlier file must have a valid timezone-aware capture timestamp strictly before
the current one. Equal, reversed and invalid timestamps are rejected. The report
uses the existing snapshot comparison engine. It can say a displayed field changed,
a record is newly observed, a record is not observed with the strongest available
coverage evidence, or comparison is uncertain. It never calls a record created,
deleted, completed or late. Duplicate grade labels are ambiguous rather than matched
by position. A failed or unrequested source cannot be compared as an empty list.
Courses present on only one side are reported as selection differences, not
enrollment changes. The report is an observation of saved files, not an institution
audit log. Snapshot v1 has no verified provider origin: matching IDs do not prove
both files came from the same Brightspace institution.

Comparison changes carry field **names** only; old/new grade values, announcement
bodies and arbitrary values from the lower-level comparison output are omitted
even when `--show-grades` is used. Up to 200 changes are shown, with an omitted
count. Use `d2l snapshot compare` when the full lower-level comparison contract is
needed and its more detailed output is appropriate for your privacy setting.

## Formats, files and failures

`--format text|markdown` selects a human report; `--json` selects the
`student_academic_review` schema v1 envelope. `--output` must name a new
`.txt`, `.md`/`.markdown` or `.json` file matching the selected format.
The shared exporter validates the destination, creates it exclusively, limits
output to 5 MiB, and removes temporary files after a failed publication.
Without `--output`, no file is written. Academic reports are private data;
on Windows, output file permissions are inherited from the parent folder.

Each input must be an explicitly named regular, non-symlink UTF-8 file of at
most 5 MiB. The shared loader validates snapshot schema v1, at most 100 courses
and 50,000 records per file. Invalid options exit 2 before any file read.
Malformed or inaccessible inputs exit 1 with fixed error codes; errors do not
echo paths, snapshot content or parser messages. Partial saved evidence still
produces a report: this offline command reports the saved status rather than
replaying a provider operation.

This command differs from live `student briefing` (which reads current supported
sources), count-focused `student overview`, `assignments plan` (an assignment-only
view), and local `academic search` (query matching). It combines saved records
and optional observed changes in one student-facing review without provider calls.
