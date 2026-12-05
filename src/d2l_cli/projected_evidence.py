"""Strict offline input contract for separately versioned projected academic evidence.

The caller supplies one explicit file. This module does not authenticate its
provenance or make provider requests. Every error is a fixed, path-free code.
"""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime
from pathlib import Path
from typing import Any

from d2l_cli.snapshot_compare import MAX_COURSES, MAX_INPUT_BYTES, MAX_RECORDS, SOURCES

KIND = "projected_academic_evidence"
SCHEMA_VERSION = 1
AVAILABILITY = frozenset({"observed_value", "observed_null", "unavailable", "unknown"})
COMPLETENESS = frozenset({"complete", "potentially_truncated", "unknown"})
SOURCE_STATUS = frozenset({"success", "failed", "not_requested"})
MAX_TEXT = 2000
MAX_PROFILE = 80
MAX_ID = 32


class EvidenceError(ValueError):
    """A fixed error code, without source text, paths, or parser details."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _require(ok: bool) -> None:
    if not ok:
        raise EvidenceError("invalid_structure")


def _keys(value: object, expected: set[str]) -> dict[str, Any]:
    _require(type(value) is dict and set(value) == expected)
    assert isinstance(value, dict)
    return value


def _id(value: object) -> bool:
    return (
        type(value) is str and 1 <= len(value) <= MAX_ID and value.isascii() and value.isdecimal()
    )


def _text(value: object, *, max_length: int = MAX_TEXT) -> bool:
    return type(value) is str and len(value) <= max_length


def _timestamp(value: object) -> datetime:
    _require(type(value) is str and len(value) <= 40)
    assert isinstance(value, str)
    try:
        parsed = datetime.fromisoformat(value)
        _require(parsed.tzinfo is not None and parsed.utcoffset() is not None)
    except (ValueError, OverflowError):
        raise EvidenceError("invalid_timestamp") from None
    return parsed


def _field(value: object) -> None:
    field = _keys(value, {"state", "value"})
    _require(type(field["state"]) is str and field["state"] in AVAILABILITY)
    if field["state"] == "observed_value":
        _require(_text(field["value"]))
    else:
        _require(field["value"] is None)


def _scope_ids(value: object) -> list[str]:
    _require(type(value) is list and len(value) <= MAX_COURSES)
    assert isinstance(value, list)
    _require(all(_id(item) for item in value) and len(set(value)) == len(value))
    return value


def _records(value: object, source: str, course_id: str) -> int:
    _require(type(value) is list and len(value) <= MAX_RECORDS)
    assert isinstance(value, list)
    fields = {
        "assignments": {"title", "due_date", "submission_status", "score"},
        "grades": {"label", "displayed_grade", "displayed_points"},
        "announcements": {"title"},
    }[source]
    for record in value:
        expected = {"course_id", *fields}
        if source != "grades":
            expected.add("id")
        item = _keys(record, expected)
        _require(item["course_id"] == course_id)
        if source != "grades":
            _require(_id(item["id"]))
        for name in fields:
            _field(item[name])
        # Search and situation need an observed label. Unknown titles remain
        # expressible, but cannot be searched by guessed text.
    return len(value)


def validate_evidence(document: object) -> dict[str, Any]:
    """Validate one bounded v1 projected document without changing values."""
    _require(type(document) is dict)
    assert isinstance(document, dict)
    if document.get("kind") != KIND or type(document.get("schema_version")) is not int:
        raise EvidenceError("unsupported_evidence_format")
    if document["schema_version"] != SCHEMA_VERSION:
        raise EvidenceError("unsupported_evidence_format")
    doc = _keys(
        document,
        {"kind", "schema_version", "evidence_profile", "acquisition", "courses"},
    )
    profile = _keys(doc["evidence_profile"], {"id", "version"})
    _require(
        _text(profile["id"], max_length=MAX_PROFILE)
        and bool(profile["id"])
        and all(c.isascii() and (c.isalnum() or c in "._-") for c in profile["id"])
        and type(profile["version"]) is int
        and 1 <= profile["version"] <= 1_000_000
    )
    acquisition = _keys(
        doc["acquisition"],
        {
            "started_at",
            "completed_at",
            "requested_course_ids",
            "observed_course_ids",
            "requested_sources",
        },
    )
    start = _timestamp(acquisition["started_at"])
    end = _timestamp(acquisition["completed_at"])
    if start >= end:
        raise EvidenceError("invalid_chronology")
    requested_ids = _scope_ids(acquisition["requested_course_ids"])
    observed_ids = _scope_ids(acquisition["observed_course_ids"])
    _require(set(observed_ids) <= set(requested_ids))
    requested_sources = acquisition["requested_sources"]
    _require(
        type(requested_sources) is list
        and all(type(source) is str and source in SOURCES for source in requested_sources)
        and len(requested_sources) == len(set(requested_sources))
    )
    courses = doc["courses"]
    _require(type(courses) is list and len(courses) <= MAX_COURSES)
    assert isinstance(courses, list)
    _require(len(courses) == len(observed_ids))
    seen: set[str] = set()
    total = 0
    for entry in courses:
        course = _keys(entry, {"course", "sources", "assignments", "grades", "announcements"})
        ref = _keys(course["course"], {"id", "code", "name"})
        cid = ref["id"]
        _require(_id(cid) and cid in observed_ids and cid not in seen)
        seen.add(cid)
        _field(ref["code"])
        _field(ref["name"])
        source_states = _keys(course["sources"], set(SOURCES))
        for source in SOURCES:
            state = _keys(
                source_states[source],
                {"status", "observed_at", "completeness", "observed_count"},
            )
            _require(type(state["status"]) is str and state["status"] in SOURCE_STATUS)
            count = _records(course[source], source, cid)
            total += count
            if total > MAX_RECORDS:
                raise EvidenceError("too_many_records")
            if state["status"] == "success":
                _require(source in requested_sources)
                observed_at = _timestamp(state["observed_at"])
                if not start <= observed_at <= end:
                    raise EvidenceError("invalid_chronology")
                _require(
                    type(state["observed_count"]) is int
                    and state["observed_count"] == count
                    and type(state["completeness"]) is str
                    and state["completeness"] in COMPLETENESS
                )
            else:
                _require(count == 0 and state["observed_count"] is None)
                _require(state["completeness"] is None)
                if state["status"] == "failed":
                    _require(source in requested_sources)
                    observed_at = _timestamp(state["observed_at"])
                    if not start <= observed_at <= end:
                        raise EvidenceError("invalid_chronology")
                else:
                    _require(state["observed_at"] is None)
    _require(seen == set(observed_ids))
    return doc


def load_evidence(path: Path) -> dict[str, Any]:
    """Read a single explicitly named regular UTF-8 JSON file, with no discovery."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        raise EvidenceError("file_unreadable") from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise EvidenceError("not_a_regular_file")
    if info.st_size > MAX_INPUT_BYTES:
        raise EvidenceError("file_too_large")
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError:
        raise EvidenceError("file_unreadable") from None
    if len(raw) > MAX_INPUT_BYTES:
        raise EvidenceError("file_too_large")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise EvidenceError("unsupported_encoding_utf16")

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def reject_constant(_: str) -> Any:
        raise ValueError

    try:
        document = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique_keys,
            parse_constant=reject_constant,
        )
    except UnicodeDecodeError:
        raise EvidenceError("invalid_encoding") from None
    except (ValueError, RecursionError):
        raise EvidenceError("malformed_json") from None
    return validate_evidence(document)
