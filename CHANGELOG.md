# Changelog

All notable user-visible changes are recorded here. The project follows the version policy in
[docs/RELEASING.md](docs/RELEASING.md). No version has been published yet.

## Unreleased

- Added an offline, bounded `student situation` schema v1 view for external
  assistants. It composes saved course/source evidence, explicit displayed-date
  assignment filtering, grade and announcement availability, and value-free
  observed changes with deterministic pair-scoped IDs. Installed-wheel CI
  exercises a fictional subprocess consumer. No provider route, assistant
  dependency, background service, or existing JSON contract changed.

- Added a checked-in fictional offline demonstration with three courses, two
  snapshots and four verified personal board revisions. Prepared separate
  participant and observer evaluation guides, a safe-sharing guide and a
  bounded future provider-check proposal. Installed-wheel CI now verifies the
  demo; release readiness documentation distinguishes the old v0.1.0 tag from
  the current candidate. Snapshot v1 loading now rejects duplicate JSON keys
  with the existing `malformed_json` error code.

- Clarified live versus offline command help and first-use guidance. Corrected
  guide sequencing so setup and manual login precede capture, and action search
  uses the board revision that contains the added action. Saved-file errors now
  include fixed, path-free recovery hints in human output while JSON error
  behavior remains unchanged. Expanded installed-CLI synthetic acceptance and
  documented beta readiness boundaries.

- Added one offline student workspace across saved academic evidence, optional
  manual board actions and optional observed snapshot changes; added a bounded
  personal plan with private notes hidden by default and an inert command guide.
  Source failures, unknown coverage and unverified origins remain explicit.

- Added explicit study-board revision history, personal board comparison, bounded
  local task search, all-or-nothing batch changes, and safe restoration into a
  new revision. Adjacent file hashes are checked without claims of authorship;
  missing revisions remain unverified, not corrupt. Comparison hides note values,
  and restoration preserves later actions and current provider observations.

- Added offline personal study boards with imported assignment references,
  manually authored actions, states, priorities, notes and target dates;
  immutable no-overwrite revisions; bounded text, Markdown and JSON reports;
  and read-only comparison against newer saved snapshot evidence.

- Added offline `student packet` for concise cross-course academic sections and
  optional value-free historical observations, and `student workflow` for saved
  source readiness and safe command templates. Both support text, Markdown,
  versioned JSON and exclusive export without provider or credential access.

- `d2l student review CURRENT.json [--previous PREVIOUS.json]` creates a bounded
  offline academic review from saved snapshots. It shows selected assignments,
  grade-item labels and announcement titles with per-source coverage, observed
  and omitted counts. Displayed grade values require `--show-grades`. Optional
  comparison reuses the existing engine and reports field names and uncertainty,
  without old/new private values or verified-origin claims. Text, Markdown,
  versioned JSON and exclusive export are supported; no provider calls occur.

- `d2l student briefing` selects up to five records per requested source and course from the existing student snapshot. It shows assignment names, displayed wall-clock dates and statuses, grade-item labels, and announcement titles, with per-source observed/returned/omitted counts and explicit failed or unrequested states. `--show-grades` opts into displayed grade and points strings. Supports course and source selection, a 1-100 item bound, text/Markdown, versioned JSON and secure exclusive export. No new provider requests, calculated grades, inferred deadlines or announcement read state.
- `d2l snapshot history-search FILE1.json FILE2.json [...] --query TEXT` (new, read-only, offline): searches
  assignments (name), grade items (label) and announcements (title or saved body) across 2-20 explicitly named
  saved snapshots and shows which captures contain each record. Assignments and announcements are one result
  per `(course id, provider record id)` - never merged by title, and a record renamed between captures keeps
  its identity - while grade items, which have no provider identity, are listed as individual observations
  with their saved position. Non-matching snapshots are classified (course absent, source failed, source not
  requested, not found with or without strongest coverage evidence) and never presented as proof of absence;
  results carry a validated `snapshot timeline` command template (never executed, no paths). Options:
  `--course`, `--source`, `--limit`, `--format text|markdown`, `--json` (new `snapshot_history_search` v1
  envelope), `--output`. Reuses the `snapshot history` input pipeline and bounds (plus caps on retained
  matches), reports `origin_verified: false`, never prints announcement bodies or grade values, and touches no
  network, credentials, configuration or provider service. See `docs/SNAPSHOT_HISTORY_SEARCH.md`.
- `d2l snapshot timeline FILE1.json FILE2.json [...] --course ID --source assignments|announcements --id ID`
  (new, read-only, offline): traces ONE record across 2-20 saved snapshots. Identity is course id plus the
  provider record id (never a title); grade items are refused because they have no provider identity. Every
  snapshot gets an explicit state - observed, not observed (strongest coverage evidence), missing with
  insufficient evidence, ambiguous, source failed, source not requested or course not present - and each
  adjacent pair is decided by the existing comparison engine, so a record first seen is not called created,
  one that stops appearing is not called deleted, and nothing is inferred between captures. Assignment output
  shows displayed title, due date, status and score changes (no overdue/late/completed claims); announcement
  bodies are never printed. Options: `--format text|markdown`, `--json` (new `snapshot_record_timeline` v1
  envelope), `--output`. It reuses the `snapshot history` input pipeline (bounds, timestamp ordering,
  duplicate-instant refusal, changed-file check), always reports `origin_verified: false`, and touches no
  network, credentials, configuration or provider service. See `docs/SNAPSHOT_TIMELINE.md`.
- `d2l snapshot history FILE1.json FILE2.json [...]` (new, read-only, offline): summarizes several saved
  snapshots as a chronological sequence. Files (2-20, explicitly named, never discovered) are ordered by
  their own validated `generated_at` instant - not by name or argument order - and equal instants are
  refused; each consecutive pair goes through the existing comparison engine, so statuses, grade-label and
  identity rules and the "absence is not deletion" evidence rules are unchanged. Output separates change
  events from unique records and lists incomparable sources; it carries field names only (no grade values,
  bodies or URLs) and always states that snapshot files carry no provider origin, so same-origin continuity
  is not verified. Options: `--course ID`, `--source`, `--format text|markdown`, `--json` (new
  `snapshot_history` v1 envelope), `--output`. Validation reuses the bounded `snapshot compare` loader with
  extra aggregate bounds (64 MiB, 400,000 records) and a changed-file check; it touches no network,
  credentials, configuration or provider service and never modifies the inputs. See
  `docs/SNAPSHOT_HISTORY.md`.
- `d2l academic search --group-by course|source` and `--title-only` (new, optional): `--group-by source`
  arranges the text report by source (each section shows how many courses were read ok or failed and their
  completeness, and every line keeps its course code); with either grouping the JSON gains additive `group_by`
  and `groups[]` per-group counts while `results[]` keeps its canonical order. `--title-only` skips announcement
  body matches (JSON gains `title_only: true`). Without these options the output and JSON are unchanged, and
  neither option adds a provider read.
- `d2l snapshot inspect --summary` (new, optional, text/Markdown only): a concise digest of the saved file -
  courses in the file and selected, per source how many courses were read ok, failed or not requested and in
  how many completeness is unknown, saved versus matching record counts, records filtered out by `--search`
  or omitted by `--limit`, and the failed sources. It states that it describes the saved file, not
  Brightspace's current state, and cannot be combined with `--json`. Still offline and read-only.
- `d2l assignments plan --summary` (new, optional, text/Markdown only): one line per course (rows shown,
  how many have a recognized displayed due date on how many distinct dates, how many have none, the displayed
  date range and completeness; a failed read is listed as failed, not empty) for plans over many courses.
  It cannot be combined with `--json`, honors the filters and `--limit`, exports through the existing
  exclusive `--output`, and makes no deadline claims.
- `d2l snapshot inspect SNAPSHOT.json` (new, read-only, offline): explore one saved snapshot by course
  (`--course`, exact saved id, code or name), source (`--source`), text (`--search`) and `--limit`, with text,
  Markdown, a new `snapshot_inspection` v1 JSON envelope and the existing exclusive `--output`. It reads only
  the named file through the unchanged bounded `snapshot compare` loader (no network, credentials, browser,
  configuration or provider service; nothing written unless `--output` is given). Failed and not-requested
  sources are distinguished from a successful empty read and their records are never shown, grade items show
  only their saved position, announcement bodies are searched but printed only as an opt-in bounded preview
  (`--show-body-previews`), and detail references are never read. See `docs/SNAPSHOT_INSPECT.md`.
- `assignments plan --group-by course` now prints (and the JSON groups carry) a per-course workload line:
  rows shown, how many have a recognized displayed due date, on how many distinct displayed dates, and how
  many have none, plus the saved completeness. Counts cover only the rows shown; a failed course read has no
  line and is not called empty. `--group-by date` output and JSON are unchanged. `assignments plan --output`
  export (already provided by the shared exclusive exporter) now has dedicated regression coverage: exact
  match with the printed report, refusal of existing files, unsafe names, mismatched extensions and link
  parents, no file on total failure, partial reports marked partial, fixed write-failure codes and no extra
  provider reads. Assignment dates are still never combined with calendar events or compared with the clock.
- `d2l academic search --query TEXT` (new, read-only): finds a title across assignments, grade items and
  announcements (default) and, opt-in with `--source content`, course content, so a student does not have to
  know which source holds an item. Local, case-insensitive, Unicode-folded matching over records the
  existing readers already return; no detail page, feedback, attachment or URL is fetched, and announcement
  bodies are matched but never printed. Options: `--course`, `--max-courses`, `--all-courses`, `--source`
  (repeatable), `--limit` (1-200), `--format text|markdown`, `--json` (new `academic_search` v1 envelope) and
  `--output`. Failed sources are reported as failed (not empty), a no-match result is never presented as
  proof of absence, grade hits carry a positional reference (not an identity), and `service_calls` counts
  service invocations, not HTTP requests. Each requested source is read once per selected course.
- `d2l snapshot compare OLD.json NEW.json --summary` (new, optional, text only): prints a concise digest of
  the existing comparison (differences by status and source, affected courses, sources that could not be
  compared, and whether the result contains uncertainty) instead of every change. It stays offline (the two
  named files only, no credentials, browser or writes), never repeats record values, treats a record missing
  without boundary evidence as "not provably removed" rather than a difference, and cannot be combined with
  `--json`. Default text and the comparison JSON are unchanged.
- `d2l content tree --module <id>` and `d2l content search --module <id>` (new, optional): show or search
  only one exact module (by its numeric id) and what is inside it, so a deeply nested module can be read
  without printing the whole tree. Scoping is local to the single table-of-contents read, so there is no
  extra provider request. An absent, non-unique or topic id is refused (never resolved by name), depth and
  line bounds still apply, and the default output and JSON are unchanged (`scope` and `module_id` appear
  only when `--module` is used).
- `d2l student overview --source <name>` (new, optional, repeatable): read and summarize only the chosen
  sources (`assignments`, `grades`, `announcements`), so a focused report does not fetch unused sources.
  Combined with `--course` it gives a one-course, one-source summary. Unrequested sources are reported as
  "not requested" (JSON `null` counts and a new `requested_sources` list), never as zero, empty or failed.
  Without `--source`, or naming all three, the output and JSON are unchanged. Service-call accounting is
  one read per selected course and requested source.
- `d2l assignments plan` (new, read-only): regroups the assignments already read for the dashboard by
  displayed due calendar date (`--group-by date`, default) or by course, with a separate "date not
  recognized" section, a recognized/unrecognized summary, `--due-date`, `--search`, `--source-status`,
  `--limit`, text, Markdown and a new `assignments_plan` v1 JSON envelope. Dates are provider-displayed,
  timezone-naive wall-clock values grouped as displayed and never compared with the system clock, so there
  is no due-today, overdue or late wording. Failed course reads are reported as failed, not empty. No
  additional provider request is made and existing dashboard output and JSON are unchanged.
- Test-source hygiene: literal bidirectional-override, zero-width and control characters in 12 test files
  were replaced by explicit escapes (each file's syntax tree was verified identical, and the suite result is
  unchanged), and a guard test now fails if one reappears in `src`, `tests` or `scripts`. No runtime change.
- Added a student-workflow scenario suite covering one and twenty courses, non-Latin names, empty and
  partial reads, grade items without a displayed grade, announcements without timestamps, filters that match
  nothing, snapshot comparison with a failed source, hostile Markdown, invalid export destinations, a closed
  pipe, an expired session, request-budget exhaustion and agent JSON purity, plus a check that presentation
  options (`--sort`, `--search`, `--limit`, `--format`, `--json`, ...) never change the provider reads.
- `assignments dashboard` text and Markdown now summarize the shown rows by date evidence ("Of the 5
  shown: 3 with a recognized displayed due date, 2 with none."), so a student sees how many deadlines are
  unknown without scanning. It counts only shown rows and states no overdue, late or completed status.
- `assignments dashboard` no longer says "No assignments to show." when a local filter (`--search`,
  `--due-date`, `--source-status`) hid every observed assignment. It now says that N observed
  assignment(s) were hidden by the active filters, which is not a sign that none exist; with a failed
  course read it reports both facts. JSON is unchanged. Regression tests cover recognized and missing
  dates, stable ties, wall-clock values in daylight-saving gap and fold hours, partial failures across
  displays, 1/50/500-row workloads and hostile titles.
- `d2l courses list --ids` (new, optional): adds the numeric course id as a first text column so the id
  needed by `--course <id>` commands can be read without `--json`. The default listing and all JSON are
  unchanged, and no extra provider request is made. Course text is sanitized as before.
- `d2l courses resolve --explain` (new, optional, text only): also prints on stderr which rule matched
  (course id, exact code, exact name, unique prefix or unique substring). Stdout, JSON, the match precedence
  and the refusal to pick among ties are unchanged; `--explain` cannot be combined with `--json`.
- Documented and froze the cross-course course ordering (numeric-id string order, e.g. `1, 10, 2`) as a
  compatibility decision; no ordering was changed.
- Fixed: human-readable output no longer crashes with an uncaught `UnicodeEncodeError` traceback when stdout
  or stderr use a code page or pipe that cannot encode a character (for example the em dash in report
  headings, or non-Latin course names, on a legacy Windows code page). Unencodable characters now print as
  `?`. JSON output is unaffected: it is ASCII-only and lossless.
- `d2l diagnostics` text output now ends with "Next steps" that say how to fix an invalid
  `D2L_CLI_BASE_URL`, reinstall missing dependencies, handle an unsupported Python or platform, install the
  Chromium browser, and what the command did not verify (a stored or valid session, site compatibility).
  The hints are text only and never print a path, credential or the rejected URL; `--json` is unchanged.
- `assignments dashboard` (text and Markdown) no longer prints "No assignments to show." directly under a
  course whose read failed. It now says how many courses were read, how many failed, and that the result
  is not a complete answer. A run with no failures keeps the old wording. JSON output is unchanged, and a
  test now freezes the top-level and per-course keys of all four cross-course view envelopes.
- Regression tests for complex course hierarchies: duplicate titles, empty modules, depth and line bounds,
  hostile titles and local search (case, whitespace, accents, type filters, result bounds). No behavior change.
- Course-selection errors now say what to do next (human-readable stderr text only; exit codes, JSON and
  stdout are unchanged). An ambiguous query lists each candidate with its id, code, name and semester,
  says how many more were cut, and asks for the numeric id or a more specific code or name; "not found"
  and "inactive or inaccessible" point to `d2l courses list`. A non-numeric `--course` id on commands that
  need the numeric id now says to find it with `d2l courses resolve "<name or code>"`.
- Fixed: with more active courses than `--max-courses` (default 10), `snapshot`, `overview`-style views
  (`grades overview`, `assignments dashboard`, `announcements overview`, `student overview`) failed with
  the unhelpful "course selection or normalized data is invalid". They now say how many courses were
  selected, that no course was read, and to raise `--max-courses` (up to 20) or narrow with `--course`.
  The exit code (1), the before-any-read behavior and stdout are unchanged.
- Every `--course` option's help said "see 'd2l courses list'", whose text output has no id column; it now
  points to `d2l courses resolve`. Root help states which commands work offline and which need a login.

## 0.1.0 (2026-11-30)

First public version. 2026-11-30 is the proposed release date approved for the changelog; the version is not
published, tagged or released until the owner separately approves each of those steps.

### Commands and views

- Read-only commands for courses, assignments (list and cross-course overview), visible grade
  items, announcements, a combined academic overview, and syllabus discovery and retrieval, each
  with a documented JSON mode (see [docs/MACHINE_INTERFACE.md](docs/MACHINE_INTERFACE.md)).
- Cross-course read-only views: `grades overview`, `assignments dashboard`,
  `announcements overview` and `student overview`, with bounded `--course` selection through
  the existing resolver, versioned JSON envelopes and safe text/Markdown output (see
  [docs/ACADEMIC_VIEWS.md](docs/ACADEMIC_VIEWS.md)). Offline-tested only.
- Local display filters for the cross-course views: `--search`, `--source-status`,
  `--items-per-course`, `assignments dashboard --limit` and `--sort name`. They never change
  completeness, partial status or observed counts, and unfiltered JSON is unchanged.
- `d2l content search`: local title search and type filter over the single course content tree read
  ([docs/CONTENT_SEARCH.md](docs/CONTENT_SEARCH.md)).
- `content tree` text output is an indented outline with `[file|module|other: <type>]` labels,
  `(empty module)` markers and explicit `--max-depth` / `--max-lines` bounds; its JSON is unchanged.
  Malformed `--course` / `--topic` ids fail with exit 2 before any credential access.
- `syllabus find` prints plain-language status notes on stderr; advisory syllabus file names never
  use Windows reserved device names.
- Experimental read-only calendar events (`calendar list`, `calendar upcoming`), quiz metadata and
  your own verified attempt summaries (`quizzes list`, `quizzes attempts`), and discussion forums,
  topics and posts (`discussions forums`, `topics`, `posts`), documented in
  [docs/ACTIVITIES.md](docs/ACTIVITIES.md).
- `d2l --version`, which does not depend on the distribution's name, so a rename cannot silently
  turn the reported version into `unknown`. The banner is the product name `d2l-cli` followed by
  the installed version.
- `d2l-student` console command, identical to `d2l`, for environments where another tool also
  installs `d2l`.

### Reports, snapshots and agent use

- `d2l snapshot` and `d2l snapshot compare OLD.json NEW.json`: offline, evidence-based comparison of
  two saved snapshots ([docs/SNAPSHOT_COMPARE.md](docs/SNAPSHOT_COMPARE.md)).
- `--output PATH` for `snapshot` and the cross-course views: exclusive creation of a new local
  report file ([docs/REPORT_EXPORT.md](docs/REPORT_EXPORT.md)).
- Safe Markdown reporting, an optional privacy-safe subprocess adapter for snapshot JSON consumers
  and an agent-skill preview ([docs/AGENT_INTEGRATION.md](docs/AGENT_INTEGRATION.md)).
- `d2l setup` (offline first-run guidance; writes nothing) and `d2l diagnostics --extended`
  (schema v2; offline). Root help lists first steps, exit codes and stream conventions; calendar
  course labels are stripped of terminal control characters in text output.

### Authentication and transport

- Manual browser SSO and MFA login; the resulting session is stored only in Windows Credential
  Manager and is never written to a file. The stored session is bound to the origin it was
  created for and is refused for any other configured site. A login is only saved after the
  captured session is verified with one read-only request; returning to the site's login page is
  not treated as a completed login, and a failed login leaves any existing stored session
  unchanged.
- `auth login` reports a browser that cannot start (for example missing Chromium binaries, which must
  be reinstalled after a Playwright update) as a fixed `error:` with the `playwright install chromium`
  hint, instead of an uncaught exception whose text could include a local profile path.
- GET-only, HTTPS-only, exact-origin transport with bounded responses and privacy-safe errors.
- Optional hard request budget on the HTTP client (`max_requests`, default unlimited; a refused
  request is never sent).

### Provider-validation preparation (no live validation performed)

- `d2l validate inventory|preflight|report`: offline provider-validation planning. A versioned
  inventory and manifest (closed vocabularies, fail-closed loading, default budget of one provider
  read per target) and a closed, typed, redaction-by-construction compatibility-evidence model with
  a tenant-scoped report. No login, network or live validation
  ([docs/VALIDATION_PROTOCOL.md](docs/VALIDATION_PROTOCOL.md),
  [docs/COMPATIBILITY_EVIDENCE.md](docs/COMPATIBILITY_EVIDENCE.md)). A manifest cannot drop
  completeness questions, redaction requirements or baseline limitations, and a test ties every
  inventory route to provider source. Evidence has an `unknown` status and `unexpected_error`
  response values.
- An unwired offline harness and acceptance procedure for the first supervised validation target,
  `content_toc`, with a measured two-request ceiling
  ([docs/CONTENT_TOC_VALIDATION.md](docs/CONTENT_TOC_VALIDATION.md)). It has not been run against any
  provider.
- Attachment safety hardening with no download capability added: same-origin references refuse `..;`
  path-parameter segments, encoded control characters, `%uXXXX`, overlong UTF-8 and a third encoding
  layer; direct file names refuse bidi/format characters, `aux .pdf`-style reserved names,
  `COM¹`-style superscript devices and over-long names. An unwired, offline-only download pipeline and
  the evidence gates for any future file command are documented in
  [docs/ATTACHMENT_READINESS.md](docs/ATTACHMENT_READINESS.md) and
  [docs/ATTACHMENT_DOWNLOAD_DESIGN.md](docs/ATTACHMENT_DOWNLOAD_DESIGN.md).

### Packaging, dependencies and release tooling

- The Python distribution is named `d2l-student-cli` (the former name `d2l-cli` belongs to an unrelated
  PyPI project). The import package `d2l_cli`, the `d2l` and `d2l-student` commands, the
  credential-store service name and the version (`0.1.0`) are unchanged. Not published; see
  [docs/DISTRIBUTION_NAMING.md](docs/DISTRIBUTION_NAMING.md) and [docs/UPGRADING.md](docs/UPGRADING.md).
- Runtime dependency floors raised to `playwright>=1.64.1` and `typer>=0.28.0`; development tools
  updated (`mypy>=2.4.1`, `pytest>=9.2.0`, `pytest-mock>=3.17.0`, `ruff>=0.17.4`). After a Playwright
  update the Chromium build must be reinstalled with `playwright install chromium`
  ([docs/DEPENDENCY_REVIEW.md](docs/DEPENDENCY_REVIEW.md)).
- Release verification: `scripts/verify_dist.py` rejects a concrete local user path or a personal
  email address in any shipped file and honors `module-name`; CI confirms the build is reproducible;
  `scripts/release_provenance.py` records artifact hashes, versions and tag/version agreement and
  writes and publishes nothing.
- `scripts/acceptance_smoke.py` and an offline fictional student-workflow test; CI runs the smoke
  against the installed wheel. Its scrubbed environment keeps `SYSTEMDRIVE` and `WINDIR`, which
  Microsoft Store Python 3.12 needs to avoid creating a stray `%SystemDrive%` folder.
- Offline test suite on fictional fixtures, strict type checking, and a Windows CI matrix for Python
  3.11, 3.12 and 3.13.
- Documentation: upgrade guide, release process, release-candidate audit, web-merge authorship
  checklist, [security audit](docs/SECURITY_AUDIT.md) and a README warning that `pip install d2l-cli`
  installs an unrelated project.
- Released under the MIT License.

### Known limitations

- Windows only (Windows Credential Manager). Other platforms are not validated.
- Kennesaw State University's Brightspace is the only deployment validated; other institutions are
  untested and compatibility varies by institution. Live validation evidence remains limited.
- Installation is from source with `uv`. There is no PyPI package, installer or release asset.
- Login is always manual: there is no unattended SSO or MFA bypass, and no `logout` command (remove
  the stored session in Windows Credential Manager).
- Provider GET requests may leave a student-visible read-state effect in Brightspace (for example
  "viewed"). The discussion posts command refuses to run without `--acknowledge-read-state-risk`,
  which does not remove that risk.
- There is no general attachment or module-file downloader. The only file retrieval is `syllabus fetch`
  (one listed PDF, `.docx` or plain-text file, at most 8 MiB).
- Syllabus retrieval (PDF, `.docx`, plain text) is covered by offline tests only and has not been
  independently confirmed against a live institution.
- The `content_toc` validation harness has not been enabled or run against a live provider.
- Assignment lists may be incomplete for a course that exceeds one server page; grade and
  announcement lists report completeness as `unknown`.
- This tool never calculates or asserts an official final grade; the institution's Brightspace grade
  book is authoritative.
- Calendar, quiz and discussion commands are experimental: covered by offline tests only and not
  confirmed against any live institution. Quiz scores are never shown, and recurring calendar
  events are expanded only where the provider's occurrence route is available.
