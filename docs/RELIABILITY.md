# Reliability and compatibility evidence (offline)

This page records what the synthetic compatibility and reliability suites do and
do **not** show. Everything here uses fictional payloads and local doubles.
None of it is evidence about a real Brightspace tenant, and none of it changes
a feature's evidence class in [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md).

## Synthetic provider compatibility matrix

`tests/test_provider_compatibility_matrix.py` (helpers in `tests/provider_fuzz.py`).

* **Mutation fuzzing of every pure parser** (calendar events and occurrences,
  quizzes, quiz attempts, forums, topics, posts, content tree, table of
  contents, version selection, course entries). A valid fictional payload is
  taken, and every field, container and list element is replaced in turn with 28
  hostile values (null, wrong types, booleans, huge integers, `inf`/`nan`,
  100 000-character strings, terminal escapes, markup, full-width digits,
  unexpected containers, a private-text sentinel) or deleted. Contract: the
  parser returns normally **or** raises a typed `D2LError`; never a raw
  `TypeError`/`KeyError`/`ValueError`, and never copies hostile text into the
  error message. The harness is itself tested against a deliberately weak parser,
  so a vacuous pass is not possible.
* **Structural fuzzing of the three HTML parsers** (assignments, grades,
  announcements): truncation at every third offset, deletion/duplication of every
  tag, a 5 000-character attribute on every tag, 20 000-deep nesting, 300 000-
  character text, NUL/escape bytes, unclosed tables, 50x repetition. Same
  contract, plus the error message must not contain page text.
* **Targeted known-failure surfaces:** duplicate provider IDs (events, quizzes,
  attempts, forums), pagination boundary (exactly the limit accepted, one more
  refused, non-null `Next` reported as `has_more` and never followed, bare array
  accepted, wrong containers refused), thirteen malformed or zone-less timestamp
  forms in three providers, out-of-order input kept in provider order, an empty
  content tree, an empty module, a true object cycle, over-deep nesting, a topic
  from another course, and one topic ID under two parents.

**Result:** no parser defect was found; the existing fail-closed design held for
every mutation. The suites are regression guards, not a claim that unknown
tenant behavior is handled.

Documented strictness these tests pin (so a future "leniency" change is a
conscious one): a timed calendar event without a start is rejected, timestamps
must be the documented UTC `...Z` form (a zone-less or offset value is rejected
rather than assumed to be UTC), and a duplicate ID aborts the listing instead of
being merged.

## Completeness and failure principles

`tests/test_reliability_principles.py` asserts, end to end through the CLI:

| Principle | Where asserted |
| --- | --- |
| A failed source is not an empty successful source | snapshot JSON statuses, `successful_sources`, `partial` |
| An incomplete list is not proven complete | `potentially_truncated` survives to JSON and Markdown |
| Missing grades are `null`/"unknown", never zero | snapshot, `grades overview`, Markdown |
| A duplicate label is not a unique identity | rows retained, positional `index` |
| Conflicting duplicate assignment identity fails the source | `InvalidNormalizedData` |
| A missing due date is not overdue / not "no deadline" | all dashboard and snapshot formats |
| An unknown announcement date is not fabricated | no date key on announcement records |
| Displayed grade strings are not calculated grades | no final/average/GPA keys in any envelope |
| No document asserts that authenticated reads are side-effect free | scan of `docs/`, README, SECURITY |

No inconsistency was found, so no behavior or schema was changed.

## Error handling and bounded execution

* The transport never retries: 429, 401, 403, 500, 503, connect timeout, read
  timeout and connect error each produce exactly one request (asserted by call
  count) and one typed error. Client timeouts are finite for every phase.
* Rate-limit, session-expiry and not-signed-in conditions abort a multi-course
  command at the first failing read (one read, no record printed, one stderr
  line, exit 1) rather than being recorded per course; per-source failures are
  recorded and the JSON envelope says `partial: true` with stdout still a single
  JSON object.
* An unexpected non-provider exception in a reader does not print the student's
  other rows.

Static review found no `typer.echo` of provider-controlled text without
sanitization: identifiers are validated numeric, timestamps are normalized, and
free text goes through the existing sanitizers. Typer's `show_locals` default is
`False` at the minimum supported version (`typer>=0.27.2`), so an unexpected
traceback does not include local variables.

## Offline performance regression guards

`tests/test_offline_performance.py` avoids absolute wall-clock assertions. It
checks that (a) service calls depend only on courses and sources, never on the
number of records (`1 + 3 x courses`); (b) an 8x larger input costs less than 40x
(near-linear; a quadratic regression would cost about 64x) for snapshot
normalization, all four views with text and Markdown rendering, snapshot JSON and
Markdown, and wide and many-module content trees; (c) a 45 000-record snapshot
stays below a 400 MiB peak; (d) the views reuse, not copy, the snapshot's record
tuples.

Measured on the development machine (Python 3.11, Windows): 8x data cost
2.6x for normalization, 8-10x for view rendering and JSON serialization (ideal 8x);
parsing 8 000 HTML rows took 0.09-0.26 s; a 45 000-record snapshot peaked at
about 60 MiB and serialized to about 8.7 MiB of JSON. No repeated work or
unnecessary copying was found, so no production code was changed.

Environment assumptions: ordinary single-thread speed; timings use the best of
several runs to reject scheduler noise. Nothing here introduces authenticated
concurrency.
