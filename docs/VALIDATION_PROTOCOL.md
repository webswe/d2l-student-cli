# Supervised provider validation: tooling and owner protocol

**Status: tooling only. Nothing here authorizes, performs or simulates a live check.** The commands
below are offline: no login, no network, no configuration, no stored session, no provider request.
A valid manifest, a passing preflight and a clean evidence report are **not** provider evidence.

## Offline commands

```text
d2l validate inventory [--json] [--manifest]   what a later, authorized check would need
d2l validate preflight [--manifest FILE] [--json]   local schema/manifest check; no verdict
d2l validate report EVIDENCE.json [--json]     summarize recorded, redacted evidence
```

`preflight` reports `provider_compatibility: not_assessed` and
`live_validation_authorized: false` always. It reads only package metadata, the built-in inventory
and (if you name one) one explicit manifest file: regular file, no symlink, at most 256 KiB, UTF-8
(UTF-16 is refused), no duplicate keys, closed vocabularies, fixed error codes.

## Inventory and evidence classes

`validation_inventory.py` lists 11 features (course enumeration and resolution, assignments,
displayed grades, announcements, Academic Snapshot, content TOC, syllabus discovery, calendar,
quizzes, discussions). Each entry records the route family, excluded routes, evidence class, known
version requirements, completeness questions, side-effect risk, whether a safe live check has a
defensible design, required authorizations, expected redacted evidence, failure modes and stop
conditions.

| Class | Meaning |
|---|---|
| `provider_observed_single_tenant` | Used historically on the one deployment noted in [PROVIDER_NOTES](PROVIDER_NOTES.md) (courses, assignments, grades, announcements). Tenant-scoped; not a general guarantee. |
| `offline_verified` | Exercised only by fictional fixtures and mocked transports. Never elevated by this tooling. |
| `documented_only` | Reserved: a documented route with no local implementation. |

Historical evidence is preserved, not reset to unknown, and offline-tested routes are not promoted.
A manifest may only *narrow* the inventory: its evidence class must equal the inventory's, its
side-effect risk may not be understated, and its request budget may not exceed the inventory default.
A manifest also cannot *remove* caveats: it must keep every completeness question the inventory lists,
all redaction requirements, and the baseline limitations (plus `excluded_routes_not_covered` where routes are
excluded). It can add caveats. It has no field for routes or authorization at all, so it cannot widen either.

Course resolution (local matching) and Academic Snapshot (a composition) add no route of their own:
validate their constituents instead. Discussion-post retrieval is **never** part of an ordinary
safe-read batch because of its documented read-state risk; the forum listing is also held out of
the ordinary batch and needs its own risk acceptance.

## Request budget

Each target defaults to **one deliberately chosen provider read**, plus at most one counted
`/d2l/api/versions/` discovery request where the route is versioned. There is no automatic
expansion, no retry, no pagination follow-up and no fallback probe. A second request that "would be
needed" is a stop condition, not an instruction.

## Owner-operated live protocol (for a later session)

A live check needs a **separate written approval of a concrete scope**. Approve each item
explicitly; none is implied by the others:

1. **Tenant and institution** (recorded only as an alias such as `tenant-a`, never the host).
2. **Exact command** and the single route family it exercises.
3. **Course selection**, where the feature needs one (the owner picks it; the tool never enumerates
   to choose).
4. **Request count**: reads plus discovery, within the budget above.
5. **Read-state risk**: whether the GET might mark anything read, and the owner's acceptance.
6. **Retention**: only the closed observation fields of the
   [evidence model](COMPATIBILITY_EVIDENCE.md); memory-only unless the owner asks for a local file.
7. **Redaction**: no identifiers, titles, names, bodies, URLs, cookies or tokens, ever.
8. **File retrieval**: refused unless separately permitted (see the attachment gates in
   [ATTACHMENT_DOWNLOAD_DESIGN](ATTACHMENT_DOWNLOAD_DESIGN.md)).

Stop immediately on any of: an unexpected redirect or status, a rate-limit response, an
authentication prompt, a suspected read-state effect, a second request being needed, or the owner
withdrawing approval. Never automate SSO or MFA; the owner logs in manually first.

## Proposed first scope (a proposal only; not approved, not executed)

| Item | Proposal |
|---|---|
| Tenant | `<owner to name; recorded only as an alias>` |
| Feature | `content_toc` (M3 gates B and C) |
| Route | `GET /d2l/api/versions/` then `GET /d2l/api/le/{version}/{course}/content/toc` |
| Requests | 2 (1 discovery + 1 TOC read) for one owner-chosen course holding synthetic content |
| Read-state risk | Documented as unknown; TOC metadata only, no topic or file route |
| Recorded | response class, status class, expected-field and completeness-marker observations, parser outcome, advertised LE version |
| Excluded | every title, identifier, URL, body and the TOC payload itself |
| On failure | record the failure class; do not retry, probe other versions, or widen scope |
| Unlocks | Moves `content_toc` and `syllabus_discovery` from `offline_verified` to a dated, tenant-scoped observation, and informs the file-route gate |

The full acceptance procedure, measured request behavior and offline harness are in
[CONTENT_TOC_VALIDATION](CONTENT_TOC_VALIDATION.md).

Nothing in this document, the tooling or the session that produced it has approved this scope.
