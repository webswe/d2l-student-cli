"""Offline provider-validation inventory and manifest (no network, no credentials).

This module describes *what a future, separately authorized, owner-operated validation would need*.
It performs no validation, contacts nothing, and never upgrades an evidence class: an offline-tested
route stays ``offline_verified`` until a dated, tenant-scoped evidence record says otherwise.
Everything here is a closed vocabulary; no free text from a file or the provider is carried through.
"""

from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST_SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 256 * 1024
MAX_PROVIDER_READS = 3  # hard ceiling for any one target; the default is one

FEATURES = (
    "course_enumeration",
    "course_resolution",
    "assignment_listing",
    "displayed_grades",
    "announcements",
    "academic_snapshot",
    "content_toc",
    "syllabus_discovery",
    "calendar",
    "quizzes",
    "discussions",
)

# Evidence classes. ``provider_observed_single_tenant`` preserves historical use on the one
# deployment noted in docs/PROVIDER_NOTES.md; it is tenant-scoped and not a general guarantee.
EVIDENCE_CLASSES = (
    "provider_observed_single_tenant",
    "offline_verified",
    "documented_only",
)
VALIDATION_STATUSES = ("not_started", "proposed", "evidence_recorded")
SIDE_EFFECT_RISKS = ("none_known", "unknown", "documented_read_state_risk")
SAFE_LIVE_CHECK = (
    "defensible",
    "defensible_with_owner_supplied_synthetic_data",
    "validate_constituents_instead",
    "not_defensible_in_ordinary_batch",
)

COMPLETENESS_QUESTIONS = (
    "page_size_boundary_unverified",
    "pagination_marker_unknown",
    "total_or_end_marker_unknown",
    "provider_visibility_may_omit_items",
    "empty_response_is_not_proof_of_absence",
    "recurring_occurrence_paging_undefined",
)
REDACTION_REQUIREMENTS = (
    "no_identifiers",
    "no_titles_or_names",
    "no_response_bodies",
    "no_urls",
    "no_session_material",
    "enumerated_fields_only",
)
LIMITATIONS = (
    "tenant_scoped_evidence",
    "route_acceptance_by_browser_session_unverified",
    "version_acceptance_unverified",
    "get_side_effects_unverified",
    "html_layout_may_change",
    "offline_tests_are_not_provider_evidence",
    "excluded_routes_not_covered",
)
AUTHORIZATIONS = (
    "tenant_and_institution",
    "exact_command",
    "course_selection",
    "request_count_and_route_family",
    "read_state_risk_acceptance",
    "retention_and_redaction",
    "file_retrieval_permission",
)
FAILURE_MODES = (
    "authentication_required",
    "permission_denied",
    "route_not_found",
    "rate_limited",
    "redirect_refused",
    "malformed_response",
    "oversized_response",
    "network_error",
)
STOP_CONDITIONS = (
    "unexpected_redirect",
    "unexpected_status",
    "second_request_would_be_needed",
    "rate_limit_seen",
    "authentication_prompt_seen",
    "read_state_effect_suspected",
    "owner_withdraws_approval",
)
EXPECTED_EVIDENCE = (
    "response_class",
    "http_status_class",
    "expected_field_observed",
    "pagination_evidence",
    "completeness_marker",
    "parser_outcome",
    "result_shape",
    "advertised_le_version",
)

_ALL_STOPS = STOP_CONDITIONS
_COMMON_FAILURES = FAILURE_MODES
_STD_AUTH = (
    "tenant_and_institution",
    "exact_command",
    "request_count_and_route_family",
    "retention_and_redaction",
)


@dataclass(frozen=True)
class InventoryEntry:
    feature: str
    routes: tuple[str, ...]  # relative route families only; never a host or identifier
    excluded_routes: tuple[str, ...]
    evidence_class: str
    historically_observed: bool
    version_requirements: str
    completeness_questions: tuple[str, ...]
    side_effect_risk: str
    safe_live_check: str
    ordinary_batch_eligible: bool
    provider_reads: int
    version_discovery_requests: int
    authorizations: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "feature": self.feature,
            "routes": list(self.routes),
            "excluded_routes": list(self.excluded_routes),
            "evidence_class": self.evidence_class,
            "historically_observed": self.historically_observed,
            "version_requirements": self.version_requirements,
            "completeness_questions": list(self.completeness_questions),
            "side_effect_risk": self.side_effect_risk,
            "safe_live_check": self.safe_live_check,
            "ordinary_batch_eligible": self.ordinary_batch_eligible,
            "request_budget": {
                "provider_reads": self.provider_reads,
                "version_discovery_requests": self.version_discovery_requests,
            },
            "required_authorizations": list(self.authorizations),
            "expected_evidence": list(EXPECTED_EVIDENCE),
            "failure_modes": list(_COMMON_FAILURES),
            "stop_conditions": list(_ALL_STOPS),
            "depends_on": list(self.depends_on),
            "note": self.note,
        }


_NO_VERSION = "none: server-rendered or internal route; not a documented versioned API"

INVENTORY: tuple[InventoryEntry, ...] = (
    InventoryEntry(
        "course_enumeration",
        ("/d2l/le/manageCourses/api/mycourses",),
        (),
        "provider_observed_single_tenant",
        True,
        _NO_VERSION,
        ("pagination_marker_unknown", "provider_visibility_may_omit_items"),
        "none_known",
        "defensible",
        True,
        1,
        0,
        _STD_AUTH,
    ),
    InventoryEntry(
        "course_resolution",
        (),
        (),
        "offline_verified",
        False,
        "none: local matching over the course list",
        ("provider_visibility_may_omit_items",),
        "none_known",
        "validate_constituents_instead",
        True,
        0,
        0,
        ("tenant_and_institution", "exact_command"),
        depends_on=("course_enumeration",),
        note="local matching only; issues no provider read of its own",
    ),
    InventoryEntry(
        "assignment_listing",
        ("/d2l/lms/dropbox/user/folders_list.d2l",),
        (),
        "provider_observed_single_tenant",
        True,
        _NO_VERSION,
        ("page_size_boundary_unverified", "total_or_end_marker_unknown"),
        "none_known",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        0,
        (*_STD_AUTH, "course_selection"),
        note="page size control is POST-backed; no GET pagination known",
    ),
    InventoryEntry(
        "displayed_grades",
        ("/d2l/lms/grades/my_grades/main.d2l", "/d2l/lms/grades/index.d2l"),
        (),
        "provider_observed_single_tenant",
        True,
        _NO_VERSION,
        ("total_or_end_marker_unknown",),
        "none_known",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        0,
        (*_STD_AUTH, "course_selection"),
        note="displayed grades only; no final-grade claim",
    ),
    InventoryEntry(
        "announcements",
        ("/d2l/lms/news/main.d2l",),
        ("/d2l/le/news/{course}/{item}/view",),
        "provider_observed_single_tenant",
        True,
        _NO_VERSION,
        ("total_or_end_marker_unknown",),
        "unknown",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        0,
        (*_STD_AUTH, "course_selection"),
        note="list read only; per-item detail views may differ in read-state behaviour",
    ),
    InventoryEntry(
        "academic_snapshot",
        (),
        (),
        "offline_verified",
        False,
        "composition of assignments, grades and announcements",
        ("empty_response_is_not_proof_of_absence",),
        "unknown",
        "validate_constituents_instead",
        False,
        0,
        0,
        ("tenant_and_institution", "exact_command"),
        depends_on=("assignment_listing", "displayed_grades", "announcements"),
        note="validate the three constituent features; the snapshot adds no route",
    ),
    InventoryEntry(
        "content_toc",
        ("/d2l/api/versions/", "/d2l/api/le/{version}/{course}/content/toc"),
        ("/d2l/api/le/{version}/{course}/content/topics/{topic}/file",),
        "offline_verified",
        False,
        "documented LE content API; CLI selects newest advertised 1.82-1.120 or 1.30-1.75 fallback",
        ("provider_visibility_may_omit_items", "empty_response_is_not_proof_of_absence"),
        "unknown",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        1,
        (*_STD_AUTH, "course_selection"),
        note="M3 gates B and C; version discovery is a separate counted request",
    ),
    InventoryEntry(
        "syllabus_discovery",
        ("/d2l/api/versions/", "/d2l/api/le/{version}/{course}/content/toc"),
        ("/d2l/api/le/{version}/{course}/content/topics/{topic}/file",),
        "offline_verified",
        False,
        "same TOC read as content_toc; discovery performs no download",
        ("provider_visibility_may_omit_items",),
        "unknown",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        1,
        (*_STD_AUTH, "course_selection"),
        depends_on=("content_toc",),
        note="file retrieval is a separate gate (file_retrieval_permission)",
    ),
    InventoryEntry(
        "calendar",
        (
            "/d2l/api/versions/",
            "/d2l/api/le/{version}/{course}/calendar/events/myEvents/",
            "/d2l/api/le/{version}/calendar/events/myEventsWithOccurrences/",
        ),
        (),
        "offline_verified",
        False,
        "documented LE calendar API; occurrences route documented from 1.94",
        ("recurring_occurrence_paging_undefined", "provider_visibility_may_omit_items"),
        "none_known",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        1,
        (*_STD_AUTH, "course_selection"),
        note="one route per target; the documented 403/404 fallback is not exercised",
    ),
    InventoryEntry(
        "quizzes",
        ("/d2l/api/versions/", "/d2l/api/le/{version}/{course}/quizzes/"),
        (
            "/d2l/api/lp/{version}/users/whoami",
            "/d2l/api/le/{version}/{course}/quizzes/{quiz}/attempts/",
        ),
        "offline_verified",
        False,
        "documented LE quizzing API (1.82+)",
        ("provider_visibility_may_omit_items",),
        "none_known",
        "defensible_with_owner_supplied_synthetic_data",
        True,
        1,
        1,
        (*_STD_AUTH, "course_selection"),
        note="metadata list only; attempts need a separate student-permission question",
    ),
    InventoryEntry(
        "discussions",
        ("/d2l/api/versions/", "/d2l/api/le/{version}/{course}/discussions/forums/"),
        (
            "/d2l/api/le/{version}/{course}/discussions/forums/{forum}/topics/",
            "/d2l/api/le/{version}/{course}/discussions/forums/{forum}/topics/{topic}/posts/",
        ),
        "offline_verified",
        False,
        "documented LE discussions API",
        ("provider_visibility_may_omit_items",),
        "documented_read_state_risk",
        "not_defensible_in_ordinary_batch",
        False,
        1,
        1,
        (*_STD_AUTH, "course_selection", "read_state_risk_acceptance"),
        note="posts retrieval must never join an ordinary safe-read batch",
    ),
)

_BY_FEATURE = {entry.feature: entry for entry in INVENTORY}


def inventory_document() -> dict[str, Any]:
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "kind": "validation_inventory",
        "provider_verification": "not_performed",
        "entries": [entry.as_dict() for entry in INVENTORY],
    }


def build_manifest() -> dict[str, Any]:
    """The default manifest: every target ``not_started`` with its inventory's default budget."""
    targets = []
    for entry in INVENTORY:
        targets.append(
            {
                "feature": entry.feature,
                "evidence_class": entry.evidence_class,
                "validation_status": "not_started",
                "request_budget": {
                    "provider_reads": entry.provider_reads,
                    "version_discovery_requests": entry.version_discovery_requests,
                },
                "side_effect_risk": entry.side_effect_risk,
                "completeness_questions": list(entry.completeness_questions),
                "redaction_requirements": list(REDACTION_REQUIREMENTS),
                "limitations": sorted(required_limitations(entry)),
            }
        )
    return {"schema_version": MANIFEST_SCHEMA_VERSION, "targets": targets}


def required_limitations(entry: InventoryEntry) -> set[str]:
    """Limitations a manifest must keep: it may add caveats but never remove one."""
    required = {"tenant_scoped_evidence", "offline_tests_are_not_provider_evidence"}
    if entry.excluded_routes:
        required.add("excluded_routes_not_covered")
    return required


class ManifestError(Exception):
    """Fixed failure code; never a path, file content or parser message."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _need(condition: bool, code: str = "invalid_manifest") -> None:
    if not condition:
        raise ManifestError(code)


def _closed_list(value: object, allowed: tuple[str, ...], *, limit: int = 16) -> list[str]:
    _need(isinstance(value, list) and len(value) <= limit)
    assert isinstance(value, list)
    _need(all(isinstance(item, str) and item in allowed for item in value))
    _need(len(set(value)) == len(value))
    return list(value)


def _exact_int(value: object, low: int, high: int) -> int:
    _need(type(value) is int and low <= value <= high)  # bool is not accepted
    assert isinstance(value, int)
    return value


def validate_manifest(document: object) -> dict[str, Any]:
    """Strictly validate a manifest; unknown versions, keys or values fail closed.

    A manifest can only *narrow* what the inventory allows: its evidence class must equal the
    inventory's (no elevation) and its request budget may not exceed the inventory default.
    ``validation_status`` is descriptive and never authorizes a live request.
    """
    _need(isinstance(document, dict))
    assert isinstance(document, dict)
    if document.get("schema_version") != MANIFEST_SCHEMA_VERSION or (
        type(document.get("schema_version")) is not int
    ):
        raise ManifestError("unsupported_schema_version")
    _need(set(document) == {"schema_version", "targets"})
    targets = document["targets"]
    _need(isinstance(targets, list) and 1 <= len(targets) <= len(FEATURES))
    seen: set[str] = set()
    clean: list[dict[str, Any]] = []
    for raw in targets:
        _need(isinstance(raw, dict))
        _need(
            set(raw)
            == {
                "feature",
                "evidence_class",
                "validation_status",
                "request_budget",
                "side_effect_risk",
                "completeness_questions",
                "redaction_requirements",
                "limitations",
            }
        )
        feature = raw["feature"]
        _need(isinstance(feature, str) and feature in _BY_FEATURE, "unknown_feature")
        _need(feature not in seen, "duplicate_feature")
        seen.add(feature)
        entry = _BY_FEATURE[feature]
        _need(raw["evidence_class"] in EVIDENCE_CLASSES)
        _need(raw["evidence_class"] == entry.evidence_class, "evidence_class_elevated")
        _need(raw["validation_status"] in VALIDATION_STATUSES)
        _need(raw["side_effect_risk"] in SIDE_EFFECT_RISKS)
        _need(raw["side_effect_risk"] == entry.side_effect_risk, "side_effect_risk_understated")
        budget = raw["request_budget"]
        _need(isinstance(budget, dict))
        _need(set(budget) == {"provider_reads", "version_discovery_requests"})
        reads = _exact_int(budget["provider_reads"], 0, MAX_PROVIDER_READS)
        discovery = _exact_int(budget["version_discovery_requests"], 0, 1)
        _need(
            reads <= entry.provider_reads and discovery <= entry.version_discovery_requests,
            "request_budget_exceeds_inventory",
        )
        questions = _closed_list(raw["completeness_questions"], COMPLETENESS_QUESTIONS)
        redactions = _closed_list(raw["redaction_requirements"], REDACTION_REQUIREMENTS)
        limitations = _closed_list(raw["limitations"], LIMITATIONS)
        # A manifest may only add caveats and redactions; removing one would widen what a result
        # appears to establish or what may be retained.
        _need(set(entry.completeness_questions) <= set(questions), "completeness_questions_dropped")
        _need(set(REDACTION_REQUIREMENTS) <= set(redactions), "redaction_requirements_dropped")
        _need(required_limitations(entry) <= set(limitations), "limitations_dropped")
        clean.append(
            {
                "feature": feature,
                "evidence_class": raw["evidence_class"],
                "validation_status": raw["validation_status"],
                "request_budget": {
                    "provider_reads": reads,
                    "version_discovery_requests": discovery,
                },
                "side_effect_risk": raw["side_effect_risk"],
                "completeness_questions": questions,
                "redaction_requirements": redactions,
                "limitations": limitations,
            }
        )
    return {"schema_version": MANIFEST_SCHEMA_VERSION, "targets": clean}


def read_bounded_json(path: Path, *, max_bytes: int) -> object:
    """Read one explicit regular, non-link file (bounded UTF-8 JSON); fixed error codes only."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        raise ManifestError("file_unreadable") from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ManifestError("not_a_regular_file")
    if info.st_size > max_bytes:
        raise ManifestError("file_too_large")
    try:
        with open(path, "rb") as handle:
            raw = handle.read(max_bytes + 1)
    except OSError:
        raise ManifestError("file_unreadable") from None
    if len(raw) > max_bytes:
        raise ManifestError("file_too_large")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ManifestError("unsupported_encoding_utf16")

    def reject_constant(_: str) -> Any:
        raise ValueError

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            raise ValueError
        return dict(pairs)

    try:
        return json.loads(
            raw.decode("utf-8-sig"),
            parse_constant=reject_constant,
            object_pairs_hook=no_duplicates,
        )
    except UnicodeDecodeError:
        raise ManifestError("invalid_encoding") from None
    except (ValueError, RecursionError):
        raise ManifestError("malformed_json") from None


def load_manifest(path: Path) -> dict[str, Any]:
    return validate_manifest(read_bounded_json(path, max_bytes=MAX_MANIFEST_BYTES))


def preflight_report(manifest_path: Path | None = None) -> dict[str, Any]:
    """Offline preflight. Reads no session, config, token or network; assesses no compatibility."""
    from d2l_cli.app_version import installed_version

    manifest_status = "not_supplied"
    manifest_error: str | None = None
    manifest_targets = 0
    if manifest_path is not None:
        try:
            manifest_targets = len(load_manifest(manifest_path)["targets"])
            manifest_status = "valid"
        except ManifestError as exc:
            manifest_status = "invalid"
            manifest_error = exc.code
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "kind": "validation_preflight",
        "application_version": installed_version(),
        "network_activity": "none",
        "credentials_accessed": False,
        "provider_compatibility": "not_assessed",
        "live_validation_authorized": False,
        "inventory_features": len(INVENTORY),
        "ordinary_batch_eligible": [e.feature for e in INVENTORY if e.ordinary_batch_eligible],
        "excluded_from_ordinary_batch": [
            e.feature for e in INVENTORY if not e.ordinary_batch_eligible
        ],
        "manifest": {
            "status": manifest_status,
            "error_code": manifest_error,
            "targets": manifest_targets,
        },
        "notes": [
            "A valid manifest or passing preflight is not provider evidence.",
            "Live validation needs separate, explicit owner approval of a concrete scope.",
        ],
    }
