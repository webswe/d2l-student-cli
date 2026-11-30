# Supervised validation of `content_toc` (acceptance procedure)

**Status: a proposal and an offline-tested harness. Nothing here authorizes or performs a live
request.** A live run needs a separate, written approval that names the tenant and the course. This
document is the checklist that approval should be read against. It applies the general
[validation protocol](VALIDATION_PROTOCOL.md) to the first target.

## Why this target

`content_toc` (and `syllabus_discovery`, which uses the same read) is `offline_verified` only. A
dated, tenant-scoped observation would show whether one real tenant accepts the browser session at
the documented table-of-contents route and whether the parser's expected fields appear, which is
the evidence gate for everything in [ATTACHMENT_READINESS](ATTACHMENT_READINESS.md). It reads
metadata only: no topic, no file route.

## Maximum budget (a ceiling, not an authorization)

| # | Request | Why |
|---|---|---|
| 1 | `GET /d2l/api/versions/` | The CLI selects the newest advertised LE version in a bounded range; it never guesses a version. |
| 2 | `GET /d2l/api/le/{version}/{course}/content/toc` | The single content-tree read for one owner-chosen course. |

No other request: no second course, no other version, no file route, no retry, no re-login probe.

**Measured, not assumed.** Using `respx` with fictional payloads, the existing `d2l content toc`
path sends exactly these two GETs and nothing else (tests in `tests/test_content_toc_validation.py`).
Reading the code shows why: the stored session is loaded from the OS credential store (no network),
the HTTP client sends one request per call, 401/403/429/5xx are raised and never retried, and
redirects are never followed. Two facts the earlier docs did not state plainly:

- **The `versions` request is authenticated.** The client attaches the stored session header to every
  request, including version discovery. It is not an anonymous probe.
- **An ordinary `d2l content toc` run prints titles and identifiers** to stdout. That output must not
  be captured, pasted or committed (see "Retention").

## Preventing extra requests

Prefer the harness over the ordinary command for the real run. `content_toc_validation.run_content_toc_validation` requires a client that enforces `max_requests == 2` (a ceiling checked
immediately before each send; a refused request is not counted), validates the course id first,
refuses a reused client, never retries, and returns only a closed `Observation`. It is **not wired
to any command**; enabling a run is a separate change that needs the owner's approval of this
scope. Until then the procedure cannot be executed from the CLI, by design.

## What the owner supplies later (never in this repository)

- The tenant, recorded only as an alias like `tenant-a`.
- The course id of a course the owner knows holds harmless synthetic content, ideally with one
  empty module and one hidden item so visibility behavior can be checked by the owner out of band.
- Confirmation that the owner logged in manually and that nothing automates SSO or MFA.

## Read-state and side effects

The route is documented as a read of table-of-contents metadata. Whether it changes any
student-visible state is **not documented and not established**; the observation records
`get_side_effects_unverified`. A topic or file route would carry a separate, higher question and is
excluded. The owner should be told this before approving.

## Expected classifications

| Outcome | Observation |
|---|---|
| Both requests succeed and the tree parses | `success_json`, `2xx`, `expected_field_observed: yes`, `parser_outcome: compatible`, `result_shape` non_empty/empty, `completeness_marker: no` (the TOC documents none), `advertised_le_version` |
| Session not accepted (401 or login redirect) | `authentication_required`, status `unknown` |
| Permission denied (403) | `forbidden`, `4xx` |
| Rate limited (429) | `rate_limited`, `4xx`; **stop**, do not retry |
| Unsupported or malformed `versions` | `malformed`, 1 request, no TOC request |
| TOC shape differs | `malformed`; a contract change is a finding, not an error to work around |
| Network or TLS failure | `network_error`, status `none` |
| Anything else (404, 5xx, other) | `unexpected_error` |

A parser match is **not** proof of complete access: the TOC can omit items for provider-side
visibility reasons, and an empty tree is `empty`, never "no content".

## Observed in memory vs retained

- **In memory, discarded immediately:** the response bodies and the parsed tree. The harness never
  returns, logs or stores them.
- **Retained, only if the owner asks for a local file:** the closed observation fields (response
  class, status class, expected-field/pagination/completeness observations, parser outcome, result
  shape, error category, selected LE version, request count, limitations, tenant alias, date).
- **Never retained:** titles, identifiers, URLs, names, grades, cookies, headers, raw JSON or HTML.
  The residual limit stands: the tenant alias is owner-chosen, so use a neutral alias.

## Stop conditions

Stop and record the outcome (do not continue) on any of: a redirect or authentication prompt, any
non-2xx status, a rate-limit response, a suspected read-state change, anything that would need a
third request, or the owner withdrawing approval. The client budget makes the third request
impossible rather than merely discouraged.

## Success criteria and what it unlocks

One `observed_parser_compatible` observation for one tenant on one date moves `content_toc` and
`syllabus_discovery` from `offline_verified` to a **dated, tenant-scoped observation** (not a general
guarantee). It informs, but does not enable, any file route. A failure is equally useful: it is
recorded as a failure, not as an empty success.
