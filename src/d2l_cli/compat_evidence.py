"""Closed, typed compatibility-evidence model (redaction by construction).

An observation is built only from enumerated values, booleans-as-enums, bounded integers and one
calendar date. There is no free-text field, no mapping field and no way to attach a payload, so
private material has nowhere to live. It is deliberately *not* a scanner that tries to clean raw
data afterwards: a future authorized validation must produce these facts directly.

Residual limits (stated, not hidden): the tenant alias is an owner-chosen label constrained to a
pattern; the model cannot stop an owner from picking an alias that names an institution. The date
and advertised LE version are the only non-enumerated values, and both are tightly patterned.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from d2l_cli.validation_inventory import (
    FEATURES,
    INVENTORY,
    LIMITATIONS,
    ManifestError,
    read_bounded_json,
)

EVIDENCE_SCHEMA_VERSION = 1
MAX_EVIDENCE_BYTES = 256 * 1024
MAX_OBSERVATIONS = 200
MAX_LIMITATIONS = 8
MAX_REQUESTS = 10

TENANT_ALIAS = re.compile(r"tenant-[a-z0-9]{1,12}")
LE_VERSION = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}")

RESPONSE_CLASSES = (
    "success_json",
    "success_html",
    "success_bytes",
    "authentication_required",
    "forbidden",
    "not_found",
    "rate_limited",
    "redirect_refused",
    "malformed",
    "oversized",
    "timeout",
    "network_error",
    "unexpected_error",
    "not_attempted",
)
_SUCCESS = {"success_json", "success_html", "success_bytes"}
# "none": no response was received; "unknown": a response arrived but its status was not recorded.
STATUS_CLASSES = ("2xx", "3xx", "4xx", "5xx", "none", "unknown")
TRI_STATE = ("yes", "no", "unknown")
PARSER_OUTCOMES = ("compatible", "incompatible", "not_run")
RESULT_SHAPES = ("non_empty", "empty", "not_applicable")
ERROR_CATEGORIES = (
    "none",
    "authentication",
    "permission",
    "not_found",
    "rate_limit",
    "malformed_response",
    "oversized",
    "network",
    "unexpected",
)

_FIELDS = (
    "feature",
    "tenant_alias",
    "validated_on",
    "response_class",
    "http_status_class",
    "expected_field_observed",
    "pagination_evidence",
    "completeness_marker",
    "parser_outcome",
    "result_shape",
    "error_category",
    "advertised_le_version",
    "requests_made",
    "limitations",
)


class EvidenceError(Exception):
    """Fixed code only; never the rejected value."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _need(condition: bool, code: str) -> None:
    if not condition:
        raise EvidenceError(code)


def _member(value: object, allowed: Iterable[str], code: str) -> str:
    _need(isinstance(value, str) and value in tuple(allowed), code)
    assert isinstance(value, str)
    return value


@dataclass(frozen=True)
class Observation:
    feature: str
    tenant_alias: str
    validated_on: date
    response_class: str
    http_status_class: str
    expected_field_observed: str
    pagination_evidence: str
    completeness_marker: str
    parser_outcome: str
    result_shape: str
    error_category: str
    advertised_le_version: str | None
    requests_made: int
    limitations: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "feature": self.feature,
            "tenant_alias": self.tenant_alias,
            "validated_on": self.validated_on.isoformat(),
            "response_class": self.response_class,
            "http_status_class": self.http_status_class,
            "expected_field_observed": self.expected_field_observed,
            "pagination_evidence": self.pagination_evidence,
            "completeness_marker": self.completeness_marker,
            "parser_outcome": self.parser_outcome,
            "result_shape": self.result_shape,
            "error_category": self.error_category,
            "advertised_le_version": self.advertised_le_version,
            "requests_made": self.requests_made,
            "limitations": list(self.limitations),
        }


def make_observation(
    *,
    feature: str,
    tenant_alias: str,
    validated_on: date,
    response_class: str,
    http_status_class: str,
    expected_field_observed: str = "unknown",
    pagination_evidence: str = "unknown",
    completeness_marker: str = "unknown",
    parser_outcome: str = "not_run",
    result_shape: str = "not_applicable",
    error_category: str = "none",
    advertised_le_version: str | None = None,
    requests_made: int = 1,
    limitations: tuple[str, ...] = ("tenant_scoped_evidence",),
    today: date | None = None,
) -> Observation:
    """Validate every field against its closed vocabulary; raise EvidenceError otherwise."""
    _member(feature, FEATURES, "unknown_feature")
    _need(
        isinstance(tenant_alias, str) and TENANT_ALIAS.fullmatch(tenant_alias) is not None,
        "invalid_tenant_alias",
    )
    _need(type(validated_on) is date, "invalid_date")
    ceiling = (today or date.today()) + timedelta(days=1)
    _need(date(2020, 1, 1) <= validated_on <= ceiling, "invalid_date")
    _member(response_class, RESPONSE_CLASSES, "invalid_response_class")
    _member(http_status_class, STATUS_CLASSES, "invalid_status_class")
    for value in (expected_field_observed, pagination_evidence, completeness_marker):
        _member(value, TRI_STATE, "invalid_tristate")
    _member(parser_outcome, PARSER_OUTCOMES, "invalid_parser_outcome")
    _member(result_shape, RESULT_SHAPES, "invalid_result_shape")
    _member(error_category, ERROR_CATEGORIES, "invalid_error_category")
    if advertised_le_version is not None:
        _need(
            isinstance(advertised_le_version, str)
            and LE_VERSION.fullmatch(advertised_le_version) is not None,
            "invalid_version",
        )
    _need(type(requests_made) is int and 0 <= requests_made <= MAX_REQUESTS, "invalid_requests")
    _need(
        isinstance(limitations, tuple)
        and len(limitations) <= MAX_LIMITATIONS
        and len(set(limitations)) == len(limitations)
        and all(isinstance(item, str) and item in LIMITATIONS for item in limitations),
        "invalid_limitations",
    )
    # Cross-field consistency: a result cannot be both a success and a failure.
    if response_class in _SUCCESS:
        _need(error_category == "none", "inconsistent_error_category")
    else:
        _need(
            parser_outcome == "not_run"
            and result_shape == "not_applicable"
            and expected_field_observed != "yes",
            "inconsistent_failure_record",
        )
    if response_class == "not_attempted":
        _need(requests_made == 0 and http_status_class == "none", "inconsistent_not_attempted")
    return Observation(
        feature,
        tenant_alias,
        validated_on,
        response_class,
        http_status_class,
        expected_field_observed,
        pagination_evidence,
        completeness_marker,
        parser_outcome,
        result_shape,
        error_category,
        advertised_le_version,
        requests_made,
        tuple(limitations),
    )


class EvidenceRecorder:
    """Memory-only collector. It accepts typed observations, never mappings or raw payloads."""

    def __init__(self) -> None:
        self._observations: list[Observation] = []

    def record(self, observation: Observation) -> None:
        _need(type(observation) is Observation, "observation_required")
        _need(len(self._observations) < MAX_OBSERVATIONS, "too_many_observations")
        self._observations.append(observation)

    @property
    def observations(self) -> tuple[Observation, ...]:
        return tuple(self._observations)

    def document(self) -> dict[str, Any]:
        return evidence_document(self._observations)


def evidence_document(observations: Iterable[Observation]) -> dict[str, Any]:
    return {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "kind": "compatibility_evidence",
        "records": [o.as_dict() for o in observations],
    }


def parse_evidence(document: object) -> list[Observation]:
    """Rebuild observations from a document through the same closed validators."""
    _need(isinstance(document, dict), "invalid_evidence")
    assert isinstance(document, dict)
    _need(
        type(document.get("schema_version")) is int
        and document["schema_version"] == EVIDENCE_SCHEMA_VERSION,
        "unsupported_schema_version",
    )
    _need(set(document) == {"schema_version", "kind", "records"}, "invalid_evidence")
    _need(document["kind"] == "compatibility_evidence", "invalid_evidence")
    records = document["records"]
    _need(isinstance(records, list) and len(records) <= MAX_OBSERVATIONS, "invalid_evidence")
    parsed: list[Observation] = []
    for raw in records:
        _need(isinstance(raw, dict) and set(raw) == set(_FIELDS), "invalid_record")
        _need(isinstance(raw["validated_on"], str), "invalid_date")
        _need(re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw["validated_on"]) is not None, "invalid_date")
        try:
            when = date.fromisoformat(raw["validated_on"])
        except ValueError:
            raise EvidenceError("invalid_date") from None
        _need(isinstance(raw["limitations"], list), "invalid_limitations")
        parsed.append(
            make_observation(
                feature=raw["feature"],
                tenant_alias=raw["tenant_alias"],
                validated_on=when,
                response_class=raw["response_class"],
                http_status_class=raw["http_status_class"],
                expected_field_observed=raw["expected_field_observed"],
                pagination_evidence=raw["pagination_evidence"],
                completeness_marker=raw["completeness_marker"],
                parser_outcome=raw["parser_outcome"],
                result_shape=raw["result_shape"],
                error_category=raw["error_category"],
                advertised_le_version=raw["advertised_le_version"],
                requests_made=raw["requests_made"],
                limitations=tuple(raw["limitations"]),
            )
        )
    return parsed


def load_evidence(path: Path) -> list[Observation]:
    try:
        return parse_evidence(read_bounded_json(path, max_bytes=MAX_EVIDENCE_BYTES))
    except ManifestError as exc:  # file-level failures share the manifest reader's fixed codes
        raise EvidenceError(exc.code) from None


# ------------------------------------------------------------------ reporting


def _classify(o: Observation) -> str:
    if o.response_class == "not_attempted":
        return "unknown"
    if o.response_class not in _SUCCESS:
        return "failed"
    if o.parser_outcome == "incompatible":
        return "failed"
    if o.parser_outcome == "compatible" and o.expected_field_observed == "yes":
        return "observed_parser_compatible"
    return "unknown"


def compatibility_report(observations: Iterable[Observation]) -> dict[str, Any]:
    """Summarize observations per feature and tenant alias; never a blanket verdict.

    ``observed_parser_compatible`` means one response matched the parser's expected fields in one
    tenant on one date. It does not mean the feature is complete, supported, or free of side
    effects, and an empty result is reported as ``empty_result_not_proof_of_absence``.
    """
    by_feature: dict[str, list[Observation]] = {name: [] for name in FEATURES}
    for item in observations:
        by_feature[item.feature].append(item)
    inventory = {entry.feature: entry for entry in INVENTORY}
    features: list[dict[str, Any]] = []
    for name in FEATURES:
        records = by_feature[name]
        entry = inventory[name]
        scoped = []
        for rec in sorted(records, key=lambda r: (r.tenant_alias, r.validated_on)):
            outcome = _classify(rec)
            scoped.append(
                {
                    "tenant_alias": rec.tenant_alias,
                    "validated_on": rec.validated_on.isoformat(),
                    "outcome": outcome,
                    "completeness": (
                        "marker_observed" if rec.completeness_marker == "yes" else "not_established"
                    ),
                    "pagination": rec.pagination_evidence,
                    "empty_result_not_proof_of_absence": rec.result_shape == "empty",
                    "advertised_le_version": rec.advertised_le_version,
                    "limitations": list(rec.limitations),
                }
            )
        features.append(
            {
                "feature": name,
                "baseline_evidence_class": entry.evidence_class,
                "observations": scoped,
                "status": "no_new_evidence" if not scoped else "see_observations",
                "unknowns": list(entry.completeness_questions),
            }
        )
    return {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "kind": "compatibility_report",
        "scope_note": "Evidence is tenant-scoped and dated, not a general compatibility claim.",
        "features": features,
    }


def render_report_text(report: dict[str, Any]) -> str:
    lines = ["Compatibility evidence (tenant-scoped, dated; not a general guarantee)"]
    for feature in report["features"]:
        lines.append(f"- {feature['feature']}: baseline {feature['baseline_evidence_class']}")
        if not feature["observations"]:
            lines.append("    no new evidence recorded")
        for obs in feature["observations"]:
            lines.append(
                f"    {obs['tenant_alias']} {obs['validated_on']}: {obs['outcome']}; "
                f"completeness {obs['completeness']}; pagination {obs['pagination']}"
            )
        lines.append("    unknowns: " + (", ".join(feature["unknowns"]) or "none listed"))
    return "\n".join(lines) + "\n"
