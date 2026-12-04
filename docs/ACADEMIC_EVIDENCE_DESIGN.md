# Availability-aware academic evidence: design review

Snapshot v1 permits omitted nullable assignment and grade fields. The offline
readers now handle those omissions without an exception. Snapshot v1 does not
record whether an omitted or null field was observed, unavailable during the
acquisition, or lost during projection. Its existing comparison semantics are
unchanged. External applications must not label a projection of incomplete
acquisition as a native snapshot v1 capture.

## Alternatives

| Input | Benefit | Blocking cost |
| --- | --- | --- |
| Separate, versioned projected academic evidence | Clearly rejects legacy readers; can carry acquisition scope, field availability, and provenance without changing native capture | Needs validation, conversion, versioned output envelopes, and comparison eligibility across all offline academic commands |
| Additive snapshot v2 | Reuses the snapshot name and much of its structure | Conflates native capture with external acquisition; still requires versioned output envelopes and comparison rules |
| Snapshot v1 plus availability sidecar | Leaves the v1 document structurally unchanged | A reader can ignore the sidecar and silently report unavailable values as observed nulls; unsafe |

A separate projected evidence kind is the preferred direction for a later
implementation. The scope is substantial enough that this session does not
introduce a partial schema. Native snapshot v1 remains the only supported
input for `snapshot inspect`, `snapshot compare`, `student review`, `student
situation`, `student search`, and `student lookup`. A future projected format
must use a schema version or structure that legacy readers reject with a fixed,
path-free error. No projected evidence is accepted or advertised here.

## Proposed contract boundary

A future projected document would need a distinct `kind`, `schema_version`,
and `evidence_profile_version`; acquisition start and completion timestamps;
requested and observed course scope; requested sources and each actual source
outcome, observation time, completeness, and count; and per-field availability.
Publication time, if any, must be separate from acquisition time. Source
success can coexist with an unavailable field. Failed, unrequested, and
potentially truncated sources must remain distinct from successful empty
sources. The external application must establish account ownership and
institutional provenance; neither course IDs nor a document assertion prove
origin to this CLI.

For a nullable field, a candidate availability value would be one of
`observed_value`, `observed_null`, `unavailable`, or `unknown`. A non-null
value requires `observed_value`; explicit null with confirmed acquisition
requires `observed_null`; an unacquired field requires `unavailable`.
`unknown` covers legacy or otherwise indeterminate field provenance. A
fictional assignment overview with a displayed deadline but no acquired
submission status or score would represent the deadline as observed and the
other two fields as unavailable, without inventing a provider value.

The current situation, search, and lookup JSON envelopes all use nullable
record fields without availability metadata. Accepting the new input while
emitting those v1 envelopes would silently discard its central distinction.
Future support therefore needs additive, explicitly versioned output
envelopes and fixed errors for unsupported command and format combinations.
The existing engine can be reused internally after validation, but output
must preserve field availability and source uncertainty. Search bounds,
identifier identity, fixed errors, grade-value privacy defaults, announcement
body exclusion, and offline execution remain mandatory.

## Historical comparison eligibility

Compare only captures with the same authenticated application context,
acquisition profile and projection version, compatible requested and observed
scope, and strictly increasing acquisition chronology. Source-level success
and sufficient completeness must support the particular event. Compare a
field only when both captures observed that field; an unavailable field or a
change in availability is not a provider-value change. A newly observed row
cannot establish an earlier absence from a failed, unrequested, partial, or
unknown source. Duplicate identities require explicit ambiguity handling.
Changed scope or projection version requires an incompatibility outcome,
unless a future contract explicitly proves compatibility. Even eligible
comparison does not independently verify provider origin.

## External consumer responsibility

An application projecting its own evidence must bind it to a trusted account
and acquisition operation, preserve actual source outcomes and field
availability, protect private files, and authorize grade values separately.
This CLI cannot authenticate those assertions. No live provider fallback,
credential access, persistence, or application-specific trust rule is implied
by this design.
