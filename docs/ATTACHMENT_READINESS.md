# Attachment and module-file readiness

**No general attachment downloader exists, and this document does not enable one.** The only
file retrieval in the CLI is the explicit `syllabus fetch` (one TOC-verified file topic, returned in
memory). Everything below is offline preparation. It extends
[ATTACHMENT_DOWNLOAD_DESIGN](ATTACHMENT_DOWNLOAD_DESIGN.md) and the
[M3 readiness package](M3_PROVIDER_VALIDATION_READINESS.md).

## Audit of the existing helpers

| Property | Where | Result |
|---|---|---|
| GET-only | `client/http.py` | `D2LHttpClient` exposes `get`, `get_text`, `get_bytes` and one narrow `get_text_following_one_redirect`; no generic `request`. |
| Exact origin / relative targets | `client/http.py`, `attachment_safety.relative_same_origin_path` | Targets must be relative; the helper reduces a same-origin reference to a path. **Gap found and fixed:** `..;/` path-parameter segments, percent-encoded NUL/CR/LF, `%uXXXX`, overlong UTF-8 and raw non-ASCII paths were accepted; a third encoding layer is now refused too. |
| No cross-origin redirect | `client/http.py` | `follow_redirects=False`; a redirect is an error. The one exception, the Grades route, hands `Location` to a provider-specific validator and re-applies every boundary to a single relative target; `get_bytes` (the file path) has no such exception. |
| Size bounds | `client/http.py` (`get_bytes(max_bytes)`), `attachment_safety` | Stream-bounded; `Accept-Encoding: identity`; length header must be plain decimal and match. |
| Media-type allowlist | `attachment_safety.check_media_type` | Bare, exact, no lists or CR/LF/NUL. |
| Signatures | `syllabus_service._detect`, `docx_guard` | PDF is a `%PDF-` prefix check only (not structural); DOCX is validated structurally; text must be UTF-8 without NUL. |
| Exclusive publication | `write_stream_exclusively` | Private temp file, `fsync`, hard-link publish; never overwrites; temp removed on every path. Needs a filesystem that supports hard links (otherwise `publish_failed`). |
| Link safety | `_is_link` | Destination directory symlink/junction refused. A link in a *parent* directory is resolved, not refused. |
| Windows names | `safe_attachment_filename`, `write_stream_exclusively` | **Gap found and fixed:** direct callers could pass bidi/format characters, `aux .pdf`, `COM¹.txt` (reserved on Windows 11) or over-long names; all are refused now, and generated names avoid the same stems. |
| No implicit download | whole package | Test asserts no command imports the helpers or the pipeline. |

Residual limits: a process killed mid-write can leave a `.d2l-download-*.tmp` file in the
destination; the hard-link publish is not available on every filesystem; and a TOCTOU change to a
parent directory between validation and publish is not defended.

## Offline pipeline (not wired)

`attachment_pipeline.download_to_file(chunks, declared_media_type, content_length_header, title,
directory)` is dependency-injected: it receives bytes, not a URL, and imports no HTTP, socket or
subprocess module. Order: destination pre-check (before any request) -> media type -> length header
-> bounded stream (iterator always closed) -> bytes must match the declared type -> exclusive
publish of a **new** file. Nothing is created unless every check passes. It is exercised only with
fictional byte streams.

## Evidence required before any live command

A command may be proposed only when **every** item for its route is recorded, with dated,
tenant-scoped, redacted [evidence](COMPATIBILITY_EVIDENCE.md), and the owner separately approves
activation.

**Module files** (`GET .../content/topics/{topic}/file`):

1. The tenant accepts the browser session at the documented route (not inferred from version discovery).
2. Course/topic binding is confirmed from the TOC read, not from a URL the provider returns.
3. Whether the GET marks the topic viewed or otherwise changes student-visible state is known.
4. Hidden, locked and date-restricted topics remain inaccessible.
5. Observed size, media type and error semantics (400/403/404/429) match the parser's assumptions.

**Assignment attachments:**

1. A documented or owner-observed route exists (none is currently observed; do not infer one from HTML).
2. A stable attachment identity is established.
3. Permission scope, same-origin treatment and reference expiry are known.
4. Error semantics are known and no third-party host is involved.

Never traverse arbitrary provider links, and never send student credentials to a third-party host.

## Specification for a future command (not implemented)

```text
d2l content fetch --course C --topic T --output FILE
```

- One topic per invocation. No bulk, no recursion, no fetch during search or navigation.
- Destination validated first (existing report-export rules: new file, no overwrite, no links,
  Windows-safe name, bounded path) and again by the pipeline; no authentication if it fails.
- Requests: version discovery + TOC (to verify course/topic and file type) + one file GET.
- Output: a new local file only; JSON mode prints metadata (name, type, size), never bytes.
- Errors: fixed codes; no URL, title or body in any message.
- Activation requires the evidence above **and** a separate owner approval.
