# Offline academic packet

For a combined orientation view with an optional personal board, use
[`d2l student workspace`](STUDENT_WORKSPACE.md). The packet remains the
record-oriented academic report.

For manually maintained study actions based on a saved snapshot, see
[STUDY_BOARD.md](STUDY_BOARD.md). Packet output is observational evidence;
the separate board stores personal planning state.

`d2l student packet CURRENT.json` organizes one saved snapshot into a concise
cross-course packet. It reads only explicitly named snapshot files. It never
loads credentials, opens a browser, calls Brightspace, or changes the inputs.

```powershell
d2l snapshot --json --output current.json                 # live read; explicit save
d2l student packet current.json                           # offline
d2l student packet current.json --source assignments --items-per-course 10
d2l student packet current.json --previous earlier.json --format markdown --output packet.md
d2l student packet current.json --show-grades --json --output packet.json
```

The packet starts with capture time, saved and selected course counts, requested
sources, and observed record totals. Course overview rows distinguish successful,
failed, and unrequested reads. Assignment planning lists recognized displayed
dates first in wall-clock order and keeps undated or unrecognized dates separate.
The saved submission-status string is only a display string; no overdue, late,
due-today, completion, or countdown status is inferred. Grade items retain their
saved position and label; displayed grade and points strings require `--show-grades`.
Announcements show titles only, with no inferred read state or chronology.

`--course ID` and `--source assignments|grades|announcements` are repeatable.
`--items-per-course` accepts 1–100 (default 5) per source and course. Counts say
how many saved records were observed, shown, and omitted by this display limit;
they are not verified provider totals. Failed and unrequested reads have unknown
observed counts. Snapshot v1 has no verified provider origin. A source can return
success while completeness remains unknown or potentially truncated.

`--previous` requires a strictly earlier timezone-aware snapshot timestamp. The
existing comparison engine supplies bounded, value-free events (at most 200).
Observed differences do not establish creation, deletion, completion, or an
institutional audit history. Duplicate grade labels have ambiguous identity.
Earlier and current grade values and announcement bodies are excluded from
comparison events, including with `--show-grades`.

Text is the default. `--format markdown` escapes academic text and removes URLs;
`--json` emits `student_academic_packet` schema version 1. The JSON object has
`offline`, `snapshot`, `selection`, `totals`, `course_overview`, `sections`,
`comparison` (null without `--previous`), `incomplete_evidence`,
`provider_totals_verified` (false), and `notes`. Each source state in
`course_overview` has `status`, nullable `completeness` and `observed_count`,
`shown_count`, and nullable `omitted_by_limit`. Sections contain at most the
requested record limit per course and source. Assignment records include
`displayed_due_date` and `due_date_recognized`. Grade display values are null
unless requested. See [MACHINE_INTERFACE.md](MACHINE_INTERFACE.md).

The shared snapshot loader accepts only explicitly named regular, non-link UTF-8
files of at most 5 MiB, schema v1, 100 courses, and 50,000 records. An invalid
option exits 2; invalid input or chronology exits 1 with a fixed diagnostic and
no report. `--output` creates exactly one new matching `.txt`, `.md`/`.markdown`,
or `.json` file through the exclusive exporter, with a 5 MiB output limit. It
never overwrites an existing file. Output is empty on stdout when exporting;
the privacy notice goes to stderr. See [REPORT_EXPORT.md](REPORT_EXPORT.md).

Use `student review` for detailed per-course evidence. The packet presents
cross-course sections for manual planning and a shorter overview.
