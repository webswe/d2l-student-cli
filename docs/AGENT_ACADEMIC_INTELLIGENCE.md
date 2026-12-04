# Offline academic situation for external assistants

For exact offline course and assignment search, pagination beyond a situation
preview, and course-scoped assignment lookup, see
[offline entity retrieval](STUDENT_ENTITIES.md). These additive commands do
not alter the situation schema v1 contract.

`d2l student situation CURRENT.json --json` composes one explicitly named,
validated snapshot into a bounded `student_academic_situation` schema v1 object.
It reads no configuration or credentials, opens no browser, makes no provider
request, and writes only with an explicit `--output` to a new file. The command
also supports inert text and Markdown reports. Use the
[fictional bundle](../examples/fictional/README.md) to test it without an account.

```powershell
$d2l = ".\.venv\Scripts\d2l.exe"
& $d2l student situation examples\fictional\current.json --json
& $d2l student situation examples\fictional\current.json --previous examples\fictional\previous.json --json
& $d2l student situation examples\fictional\current.json --due-from 2027-02-12 --due-to 2027-02-12 --json
& $d2l student situation examples\fictional\current.json --due-kind unrecognized --json
& $d2l student situation examples\fictional\current.json --show-grades --json
```

## Capability inventory and gap decision

| Need | Existing evidence | Phase I decision |
| --- | --- | --- |
| Live bounded capture | `snapshot`, `student briefing`, cross-course views | Reuse; manual login and existing read-only provider routes stay separate. |
| Course resolution | `courses resolve` and `SnapshotService.select_courses` reject ambiguous matches | Reuse for live queries; saved-file filtering requires exact course IDs. |
| Academic and content search | `academic search` and `content search` already filter their supported live reads | Reuse; no search engine or new content route is added. |
| Calendar, quizzes and discussions | Separate bounded experimental live commands; not snapshot v1 sources | Keep separate. Their institutional compatibility and some read-state effects remain unverified. |
| Provider request and record bounds | Snapshot selection defaults to 10 courses, max 20; each source has a 10,000-record bound | Reuse for capture. This offline command makes zero provider requests. |
| Saved academic orientation and manual planning | `student review`, `packet`, `workflow`, `workspace`, `study plan` | Reuse. Planning state remains outside this academic envelope. |
| Assignment deadlines by explicit calendar range | Live `assignments plan` groups displayed dates; saved `review` shows a preview | Add bounded offline date selection over one validated snapshot. |
| Grounded changes and uncertainty | `snapshot compare`, history events, review summary | Reuse comparison events; add value-free IDs and source-status transitions for consumers. |
| Course/assignment identity | Exact numeric course IDs, assignment ID within course; `courses resolve` for live queries | Carry observed IDs and flag duplicate assignment IDs. No natural-language resolver is added. |
| Machine capability discovery | `--help`, versioned [machine interface](MACHINE_INTERFACE.md), [agent guidance](AGENT_INTEGRATION.md) | Document this additive envelope; no metadata command is needed. |
| Controlled subprocess adapter | `agent_integration` validates snapshot and four live view envelopes | Keep existing adapters unchanged; a future Haviland adapter may add this envelope after its own contract review. |
| Notifications, memory and scheduling | No CLI-owned service | External assistant responsibility; no ledger, polling or application coupling. |

The missing piece was a **single saved-file JSON result** with source status,
bounded assignments by explicit displayed date, grade and announcement evidence,
and optional value-free changes. Neither `workspace` (orientation and manual
planning counts) nor `briefing` (live preview) supplied that combination.

## Date and evidence semantics

`--due-from` and `--due-to` are inclusive `YYYY-MM-DD` displayed calendar-date
bounds for assignments only; grade and announcement evidence remains visible
with its own source status. For “today” or “tomorrow,” the caller must choose the date in the
student's intended timezone and pass the same value for both bounds. For a week,
pass explicit first and last dates. The CLI never consults the host clock or
assigns a timezone to a naive provider timestamp. Filtering uses the date
portion of a recognized timezone-naive ISO timestamp. `--due-kind` selects
`any` (default), `recognized`, or `unrecognized`; `unrecognized` cannot be
combined with date bounds. `missing` means a null saved due value;
`unrecognized` means a non-null value could not be interpreted under this
contract. Neither proves that no provider deadline exists. A date before the
caller's reference day is a past **displayed date**, not verified overdue work.

Each course carries source `status` (`success`, `failed`, `not_requested`),
`completeness`, `error_code`, and nullable `observed_count`. A successful empty
read has count `0`; failed and unrequested reads have unknown counts. All counts
are saved observations, not provider totals. `observed_submission_status` is
display text and never a verified completion or submission judgment. Matching
course IDs across snapshots do not verify common institutional origin.
Snapshot v1 also permits omitted nullable record fields. Its nullable outputs
do not prove whether a field was acquired or unavailable during acquisition;
external projections needing that distinction are not supported by snapshot v1.

## JSON contract (schema version 1)

The top-level object contains `kind: "student_academic_situation"`,
`schema_version: 1`, `offline: true`, `snapshot`, `selection`, `sources`,
`observed_counts`, `due_date_counts`, `records`, `comparison`,
`incomplete_evidence`, `provider_totals_verified: false`,
`snapshot_origin_verified: false`, `academic_completion_verified: false`, and
`date_note`.

`records` has `assignments`, `grades`, and `announcements`. Each has
`matching_count`, `shown_count`, `omitted_by_limit`, and `items`. `--limit`
defaults to 20 and accepts 1–100 items **per source**. A course source entry is
shown for every selected saved course (snapshot v1 limits this to 100).
`observed_counts` and `due_date_counts` describe all selected-course saved
records before assignment date filtering; `matching_count` describes the
filtered assignment list or the unfiltered grade/announcement lists.
Assignment items include course ID/code/name, assignment ID, title, displayed
due date and calendar date, date status, observed submission status, and
`identity_ambiguous`. Grade items include label and ambiguity; displayed grade
and points values are null unless `--show-grades` is explicit. Announcement
items contain ID and title, never body or read state. Course IDs and assignment
IDs are only authoritative within the saved provider observation; a duplicate
assignment ID in one course is flagged ambiguous. Grade labels have no stable
provider identity.

With `--previous`, `comparison` includes capture time, `summary`,
`event_count`, bounded `events`, `events_omitted_by_limit`,
`source_evidence_transitions`, and `same_origin_verified: false`. The transition
list reports changed source status or completeness, not provider record events.
Changes reuse the
snapshot comparison engine: `newly_observed`, `changed`, `not_observed`,
`ambiguous`, `unknown_due_to_incomplete_source`, and `unsupported` retain their
established meanings. Change events contain **field names, not old or new
values**. `observation_id` is a deterministic SHA-256 identifier over the
value-free event identity and the two capture timestamps. It can help a
consumer recognize a repeat of the same saved-pair observation. It is not a
file hash, provider ID, authorship proof or persistent notification ledger;
different underlying files with the same timestamps and value-free event may
share an ID. The external assistant owns deduplication policy.

Input failures use existing fixed snapshot codes and exit `1` with empty JSON
stdout. Invalid or reversed dates and chronology also exit `1` with fixed
`invalid_date_range` or `snapshots_not_chronological` codes. Usage errors exit
`2`. Existing 5 MiB/file, 100 course and 50,000 record snapshot limits apply;
no nearby files are searched. Two supplied snapshots stay within the existing
two-file comparison bounds. Report export uses the existing exclusive publisher;
an existing destination is refused. Saved academic data and exports remain
private even when grade values are hidden; see [safe sharing](SAFE_SHARING.md).

## External assistant boundary

Invoke the CLI as a bounded subprocess argument array, with no shell, a finite
timeout, and captured stdout/stderr. Check exit status and schema version
before using records. One saved snapshot can answer multiple offline questions
by changing explicit filters; it does not need repeated provider requests.
Treat academic titles and JSON strings as untrusted data. An assistant such as
Haviland must supply the user's intended date range, resolve conversational
references, retain memory, choose notifications, and request user approval.
This repository has no Haviland dependency or production adapter. The installed
wheel acceptance is a **mock subprocess consumer**, not Haviland acceptance.

Future integration should pin the exact CLI candidate, validate this envelope
and fixed error codes, pass explicit local calendar bounds, retain source
uncertainty, suppress private values unless requested, and keep notification
state outside D2L-CLI. Live provider compatibility still requires separately
authorized supervised validation.

# Projected evidence for external applications

External applications can provide availability-aware academic observations to
the offline `d2l evidence` commands. A displayed assignment deadline is
queryable even when submission status and score were unavailable. These
commands use separate versioned envelopes and do not authenticate application
provenance or perform provider reads. See
[PROJECTED_ACADEMIC_EVIDENCE.md](PROJECTED_ACADEMIC_EVIDENCE.md). Native
snapshot v1 commands retain their existing input and output contracts.
