# Saved academic workflow guidance

For source readiness alongside saved courses and optional manual planning, see
the [offline student workspace](STUDENT_WORKSPACE.md). `d2l guide` prints inert
command sequences for common tasks.

To turn a saved snapshot into an explicitly authored local study plan, use
[`d2l study`](STUDY_BOARD.md). The workflow command only assesses source readiness.

`d2l student workflow CURRENT.json` assesses the saved data in an explicitly
named snapshot without calling Brightspace or loading credentials. Optional
`--previous PREVIOUS.json` validates a strictly earlier capture and enables
historical command templates.

```powershell
d2l student workflow current.json
d2l student workflow current.json --previous earlier.json --json
d2l student workflow current.json --format markdown --output readiness.md
```

Each source is classified as `available` (at least one successful read with
saved rows), `empty_observation` (successful read, zero saved rows), `failed`, or
`not_requested`. A snapshot with no selected courses is `no_courses`. Counts of successful, failed, and unrequested course reads are
shown separately. `complete` in JSON means every selected course has the
strongest *saved page-boundary evidence*; it does not verify provider totals.
Historical readiness is `previous_required` or `available` after chronology
validation. Snapshot origin remains unverified even when a pair is valid.

Suggested commands are inert templates with `CURRENT.json` and `PREVIOUS.json`
placeholders. The CLI does not echo the supplied paths or execute a suggestion.
Replace placeholders yourself. A failed or unrequested source is never described
as containing zero records. The readiness result is about local saved evidence,
not account health or current provider data.

Text and Markdown reports and a `student_workflow_plan` schema v1 JSON envelope
are supported. JSON keys are `kind`, `schema_version`, `offline`, `snapshot`,
`readiness`, `historical`, `suggested_commands`, `incomplete_evidence`, and
`notes`. `readiness` contains one entry per academic source with `state`,
`successful_reads`, `failed_reads`, `unrequested_reads`, nullable
`observed_count`, `partial`, and `complete`. `historical.same_origin_verified` is null
without a previous file and false with one.

Inputs and exports follow the same bounds and failure rules as
[STUDENT_PACKET.md](STUDENT_PACKET.md). Use `d2l student packet` to produce a
report after checking readiness; use `d2l student review` for detailed evidence.
