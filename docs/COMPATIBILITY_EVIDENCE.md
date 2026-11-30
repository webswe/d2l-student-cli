# Redacted compatibility evidence

`compat_evidence.py` is a closed, typed model for recording what a validation observed without
retaining private data. It is **redaction by construction**: an observation has no free-text field,
no mapping field and no way to attach a payload.

## What an observation contains

`feature` (closed list), `tenant_alias` (`tenant-` plus 1-12 lowercase letters/digits), `validated_on`
(a date), `response_class`, `http_status_class`, `expected_field_observed`, `pagination_evidence`,
`completeness_marker` (each `yes`/`no`/`unknown`), `parser_outcome`, `result_shape`,
`error_category`, an optional `advertised_le_version` (`N.N`), `requests_made` (0-10) and up to eight
`limitations` from a closed list. Cross-field rules refuse contradictory records (a success with an
error category, a failure claiming a compatible parse).

Never stored: names, grades, titles, course content or identifiers, instructor names, cookies,
authorization headers, tokens, raw HTML or JSON, institution URLs, file contents. No hashes of
low-entropy personal values are kept either.

## Design rules

- The recorder accepts `Observation` objects only. Dictionaries, strings and bytes are refused, so a
  raw payload cannot be inserted by mistake.
- Evidence is **memory-only** unless the owner explicitly exports it; there is no recording command.
- Loading re-runs every closed validator, rejects unknown versions and keys, nested structures,
  duplicate keys, UTF-16, non-regular files and inputs over 256 KiB, with fixed error codes.
- A fixed keyword scanner is deliberately not the mechanism; the model is closed instead.

## Residual limits

- The tenant alias is owner-chosen; the model cannot stop an alias that names an institution. Use a
  neutral alias.
- Evidence describes one tenant on one date. It is never a general compatibility claim.

## Reporting

`d2l validate report EVIDENCE.json [--json]` groups observations by feature and tenant alias.
Outcomes are `observed_parser_compatible` (one response matched the parser's expected fields),
`failed` (an error response or an incompatible parse) or `unknown` (not attempted or inconclusive).
A parser match is not proof of complete access; completeness is reported as `marker_observed` or
`not_established`, and an empty result carries `empty_result_not_proof_of_absence`. Features with no
evidence keep their baseline class and listed unknowns. A failed check is never reported as a
successful empty result.
