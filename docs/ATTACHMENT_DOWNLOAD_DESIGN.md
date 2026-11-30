# Attachment and module-file download: design and deferred plan

Status: **design only. No downloader exists and none is claimed.** This turns the
Milestone 4 roadmap item into an actionable, evidence-gated plan.

## What exists and can be reused

| Primitive | Where | Guarantee |
| --- | --- | --- |
| `D2LHttpClient.get_bytes` | `client/http.py` | GET only; exact origin; relative path only; no redirect following; declared and streamed size bound; media-type allowlist; session-expiry detection |
| Course/topic binding | `syllabus_service.py` | A topic is fetched only if the course's own TOC lists it as a fetchable file; ids must be numeric before any request |
| Version selection | `providers/brightspace_content.py` | Bounded advertised LE range, no guessing after a failure |
| Content validation | `docx_guard.py`, signature/UTF-8 checks | Type-specific structural limits |
| Filename policy | syllabus fetch | The output name never comes from the provider |
| Terminal/Markdown sanitizers | `announcement_sanitizer.py`, `markdown_report.py` | Inert provider text |

Module files that are Brightspace *content topics* are already reachable through
the syllabus path; the design below generalizes that path only after evidence.

## Missing provider evidence (blocking)

1. **Assignment attachments**: no route or field has been observed for downloading
   the files an instructor attached to an assignment; the assignment list parser
   deliberately models no action links. Unknown: route, version, permission
   scope, whether links are same-origin, whether they are tokenized or expire.
2. **Module files**: the documented topic file route is offline-tested only;
   one live fetch is unconfirmed, and GET side effects (e.g. "viewed" tracking)
   are unknown.
3. **Visibility semantics**: whether hidden, locked or date-restricted files are
   refused (and with what status) is unverified.
4. **Media types and sizes in practice**: unknown beyond PDF/DOCX/text.
5. **External or SimpleSyllabus links**: different origin, different trust.

## Requirements for the eventual implementation

* Separate explicit command(s) (for example `content fetch --course C --topic T`);
  never a side effect of `content tree`, never recursive, never "download all".
* One exact course id + topic id (or assignment id + attachment id once a route
  exists); resolved from the course's own listing, never from a URL the provider
  returned. Only a version-selected, documented relative path is requested.
* Same-origin only, no redirect following, no credential forwarding. A link that
  leaves the origin is reported inert, never fetched.
* Per-type allowlist, size ceiling and content validation; reject MIME/signature
  mismatch; no active-content execution; no archive extraction.
* Destination: explicit, user-chosen path with the safeguards listed in
  the report-export design (docs/REPORT_EXPORT_DESIGN.md, a design proposal added separately) (exclusive create, no overwrite,
  symlink/junction/reserved-name rejection, same-directory atomic publish,
  cleanup on failure, `0600` where applicable). The stored name is generated
  locally; provider filenames are shown only as sanitized display text.
* Privacy: a notice that files may be course-copyrighted or personal; nothing is
  uploaded anywhere.
* Failure semantics: sanitized stable error codes; no partial file; no retries on
  authorization errors.

## Tests required before merge

Fictional-only: traversal and reserved-name destinations; symlink and junction
substitution; collision and concurrent-create race; cross-origin and relative
`//host` redirect targets; MIME/signature mismatch; oversize via header and via
stream; truncated body; hidden/locked topic refusal; id of another course;
non-numeric ids; ensuring `content tree` performs no file request.

## Provider-independent helpers (implemented, unwired)

`src/d2l_cli/attachment_safety.py` implements the destination, name, size, type and origin rules
above as pure, locally tested functions. **No command, service or provider calls it**
(`test_helpers_are_not_wired_into_any_command` enforces that), so this adds no download
capability and assumes no Brightspace route or field:

| Helper | Guarantee |
| --- | --- |
| `safe_attachment_filename` | Local name from display text: NFC, Unicode letters/digits kept, separators, controls, bidi/format characters and symbols dropped, reserved device names prefixed, bounded, extension only from the caller's allowlist (never from the title). |
| `validate_content_length` | Plain ASCII decimal only; absent is allowed (the stream bound still applies); signed, padded, repeated, non-ASCII-digit or oversized values are refused. |
| `check_media_type` | Allowlisted bare type only; parameters stripped; CR/LF/NUL refused. |
| `relative_same_origin_path` | Returns `/path?query` only for the origin's exact https scheme, host and port; refuses userinfo, `//host` and `///host`, backslashes, controls, fragments, non-ASCII hosts and (even double-encoded) dot segments. It performs no request. |
| `write_stream_exclusively` | Bounded streaming into a private temporary file in the destination directory, advertised-length check, `fsync`, exclusive hard-link publication (a file or dangling symlink created meanwhile is never replaced), non-link directory required, temporary file removed on every path, transport errors from the stream propagate unchanged. |

Differences from the report writer proposed on the separate `--output` branch (`docs/REPORT_EXPORT.md` there): this helper
takes an *already chosen directory* and a *generated name* (never a user-typed path) and streams
from an iterator, so a large file is never held in memory. The two share the same
publication technique; unifying them is deferred until both are merged.

Evidence still missing before any download command can exist: the provider evidence listed above
and owner approval of the first live validation.

## Plan (owner-gated)

1. Owner authorizes a minimal read-only validation of the module-file route with
   one synthetic file (M3 readiness gate D). Record status, type and size only.
2. If the route is confirmed, implement `content fetch` reusing the syllabus
   pipeline, behind the destination safeguards above, in its own PR.
3. Assignment attachments need separate reconnaissance of the page action links
   before any parser work; until then they remain unsupported.
4. External-origin documents remain unsupported unless the owner approves a
   separate, consent-per-request design.
