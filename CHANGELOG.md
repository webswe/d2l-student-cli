# Changelog

All notable user-visible changes are recorded here. The project follows the version policy in
[docs/RELEASING.md](docs/RELEASING.md). No version has been published yet.

## Unreleased

- Release-candidate hardening: `docs/UPGRADING.md` (observed upgrade behavior for source checkouts, `uv tool`
  and plain virtual environments), a first-release preparation sequence in `docs/RELEASING.md`,
  `scripts/release_provenance.py` (artifact hashes, versions and tag/version agreement; writes and publishes
  nothing), explicit README limits (read state, files, validation tooling, Playwright browser reinstall), and a
  dated dependency review. The acceptance smoke's scrubbed environment now keeps `SYSTEMDRIVE` and `WINDIR`,
  which Microsoft Store Python 3.12 needs to avoid creating a stray `%SystemDrive%` folder.
- `auth login` now reports a browser that cannot start (for example missing Chromium binaries, which must be
  reinstalled after a Playwright update) as a fixed `error:` with the `playwright install chromium` hint, instead
  of an uncaught exception whose text could include a local profile path.

- The Python distribution is now named `d2l-student-cli` (was `d2l-cli`, the name of an unrelated PyPI
  project). The import package `d2l_cli`, the `d2l` and `d2l-student` commands, the credential-store service
  name and the version (`0.1.0`) are unchanged. Not published; see
  [docs/DISTRIBUTION_NAMING.md](docs/DISTRIBUTION_NAMING.md).

- Release-candidate audit, rename rehearsal and web-merge authorship checklist
  ([docs/RELEASE_CANDIDATE_AUDIT.md](docs/RELEASE_CANDIDATE_AUDIT.md), [docs/MERGE_AUTHORSHIP.md](docs/MERGE_AUTHORSHIP.md));
  the installed-wheel acceptance smoke now also exercises `d2l validate`.
- Optional hard request budget on the HTTP client (`max_requests`, default unlimited; a refused request is
  never sent). Adds an unwired offline harness and acceptance procedure for the first supervised validation
  target, `content_toc`, with a measured two-request ceiling ([docs/CONTENT_TOC_VALIDATION.md](docs/CONTENT_TOC_VALIDATION.md)).
  Evidence gains `unknown` status and `unexpected_error` response values.
- Validation manifest hardening: a manifest can no longer drop completeness questions, redaction
  requirements or baseline limitations (it could before). The discussions inventory entry now lists the
  topics and posts routes as explicit exclusions, and a test ties every inventory route to provider source.

- `scripts/acceptance_smoke.py` and an offline fictional student-workflow test; CI now runs the
  smoke against the installed wheel. Troubleshooting gains Windows-shell and saved-report privacy notes.
- `d2l validate inventory|preflight|report`: offline provider-validation planning. A versioned
  inventory and manifest (closed vocabularies, fail-closed loading, default budget of one provider
  read per target) and a closed, typed, redaction-by-construction compatibility-evidence model with
  a tenant-scoped report. No login, network or live validation
  ([docs/VALIDATION_PROTOCOL.md](docs/VALIDATION_PROTOCOL.md),
  [docs/COMPATIBILITY_EVIDENCE.md](docs/COMPATIBILITY_EVIDENCE.md)).
- Attachment safety hardening (no download capability added): same-origin references now refuse
  `..;` path-parameter segments, encoded control characters, `%uXXXX`, overlong UTF-8 and a third
  encoding layer; direct file names refuse bidi/format characters, `aux .pdf`-style reserved names,
  `COM¹`-style superscript devices and over-long names. Adds an unwired, offline-only
  download pipeline and the evidence gates for any future file command
  ([docs/ATTACHMENT_READINESS.md](docs/ATTACHMENT_READINESS.md)).
- `d2l-student` console command, identical to `d2l`, for environments where another tool also installs `d2l`.
  Tests no longer hard-code the distribution name, and a guard checks the import package survives a rename.

- Local display filters for the cross-course views: `--search`, `--source-status`,
  `--items-per-course`, `assignments dashboard --limit` and `--sort name`. They never change
  completeness, partial status or observed counts, and unfiltered JSON is unchanged.
- `d2l snapshot compare OLD.json NEW.json`: offline, evidence-based comparison of two saved
  snapshots ([docs/SNAPSHOT_COMPARE.md](docs/SNAPSHOT_COMPARE.md)).
- `--output PATH` for `snapshot` and the cross-course views: exclusive creation of a new local
  report file ([docs/REPORT_EXPORT.md](docs/REPORT_EXPORT.md)).
- `content tree` text output is now an indented outline with `[file|module|other: <type>]`
  labels, `(empty module)` markers and explicit `--max-depth` / `--max-lines` bounds; its JSON is
  unchanged. Malformed `--course` / `--topic` ids now fail with exit 2 before any credential access.
- `syllabus find` prints plain-language status notes on stderr; advisory syllabus file names no
  longer use Windows reserved device names.
- Internal, unwired attachment-safety helpers (no download capability): see
  [docs/ATTACHMENT_DOWNLOAD_DESIGN.md](docs/ATTACHMENT_DOWNLOAD_DESIGN.md).
- `d2l --version` and `diagnostics` no longer depend on the distribution's name, so a future
  rename cannot silently turn the reported version into `unknown`.
- Release verification: `scripts/verify_dist.py` rejects a concrete local user path or a personal
  email address in any shipped file and honors `module-name`; CI confirms the build is
  reproducible.
- README: warns that `pip install d2l-cli` installs an unrelated project, explains partial
  results, and indexes the existing documentation. New reviews: [security audit](docs/SECURITY_AUDIT.md),
  [dependency review](docs/DEPENDENCY_REVIEW.md), [distribution naming plan](docs/DISTRIBUTION_NAMING.md).
- `d2l content search`: local title search and type filter over the single course content tree read
  ([docs/CONTENT_SEARCH.md](docs/CONTENT_SEARCH.md)).

## 0.1.0 (release date pending)

First public version.

- Read-only commands for courses, assignments (list and cross-course overview), visible grade
  items, announcements, a combined academic overview, and syllabus discovery and retrieval, each
  with a documented JSON mode (see [docs/MACHINE_INTERFACE.md](docs/MACHINE_INTERFACE.md)).
- Manual browser SSO and MFA login; the resulting session is stored only in Windows Credential
  Manager and is never written to a file. The stored session is bound to the origin it was
  created for and is refused for any other configured site. A login is only saved after the
  captured session is verified with one read-only request; returning to the site's login page is
  not treated as a completed login, and a failed login leaves any existing stored session
  unchanged.
- GET-only, HTTPS-only, exact-origin transport with bounded responses and privacy-safe errors.
- Experimental read-only calendar events (`calendar list`, `calendar upcoming`), quiz metadata and
  your own verified attempt summaries (`quizzes list`, `quizzes attempts`), and discussion forums,
  topics and posts (`discussions forums`, `topics`, `posts`), documented in
  [docs/ACTIVITIES.md](docs/ACTIVITIES.md).
- Cross-course read-only views: `grades overview`, `assignments dashboard`,
  `announcements overview` and `student overview`, with bounded `--course` selection through
  the existing resolver, versioned JSON envelopes and safe text/Markdown output (see
  [docs/ACADEMIC_VIEWS.md](docs/ACADEMIC_VIEWS.md)). Offline-tested only.
- `d2l --version`.
- `d2l setup` (offline first-run guidance; writes nothing) and `d2l diagnostics --extended`
  (schema v2; offline).
- Offline test suite on fictional fixtures, strict type checking, reproducible builds, and a
  Windows CI matrix for Python 3.11, 3.12 and 3.13.
- Root help lists first steps, exit codes and stream conventions; calendar course labels are
  stripped of terminal control characters in text output.
- Released under the MIT License.

Known limitations:

- Windows only. Kennesaw State University's Brightspace is the only deployment validated; other
  institutions are untested.
- Installation is from source with `uv`. There is no PyPI package, installer or release asset.
- Syllabus retrieval (PDF, `.docx`, plain text) is covered by offline tests only and has not been
  independently confirmed against a live institution.
- Assignment lists may be incomplete for a course that exceeds one server page; grade and
  announcement lists report completeness as `unknown`.
- Calendar, quiz and discussion commands are experimental: covered by offline tests only and not
  confirmed against any live institution. Quiz scores are never shown, and recurring calendar
  events are expanded only where the provider's occurrence route is available.
- There is no `logout` command; remove the stored session in Windows Credential Manager.
