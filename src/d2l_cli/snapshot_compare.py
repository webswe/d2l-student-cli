"""Offline, evidence-based comparison of two saved ``snapshot --json`` exports.

Pure and local: no provider access, no credentials, no network, no writes. The
only I/O is reading the two explicitly named files, which are size-bounded and
must be regular (non-link) files. Every failure is a fixed code; file
contents, paths and parser messages never reach an exception.

Comparison semantics (see docs/SNAPSHOT_COMPARE.md):

* Assignments and announcements are matched by their provider identifier.
* Grade items have no provider identity, so a label is matched only when it
  appears exactly once on each side. A repeated label is ``ambiguous`` and is
  never compared by value.
* "Not observed" is not "deleted". A record missing from the newer export is
  reported ``not_observed`` only when both exports carry the strongest
  completeness evidence the snapshot can provide; otherwise it is
  ``unknown_due_to_incomplete_source``.
* A failed or unrequested source is never compared as if it were empty.
* A changed *displayed* string is not an official final-grade change.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

from d2l_cli.announcement_sanitizer import sanitize_plain_text

SCHEMA_VERSION = 1
SUPPORTED_SNAPSHOT_SCHEMA = 1
MAX_INPUT_BYTES = 5 * 1024 * 1024
MAX_RECORDS = 50_000
MAX_COURSES = 100
VALUE_LIMIT = 200
TEXT_LINE_LIMIT = 500
SOURCES = ("assignments", "grades", "announcements")
_RECORD_KEYS = {
    "assignments": "assignments",
    "grades": "grade_items",
    "announcements": "announcements",
}
# The strongest completeness evidence a snapshot source can carry: one page that
# stopped below the provider page-size boundary. It still does not verify totals.
_STRONGEST_COVERAGE = "below_page_size_boundary"


_SPECS: dict[str, tuple[str, str, tuple[str, ...], tuple[str, ...]]] = {
    "grades": ("label", "label", ("displayed_grade", "displayed_points", "displayed_weight"), ()),
    "assignments": ("id", "name", ("name", "due_date", "submission_status", "score"), ()),
    "announcements": ("announcement_id", "title", ("title",), ("body",)),
}


class CompareInputError(Exception):
    """Fixed failure code; never a path, file content, or parser message."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


# ------------------------------------------------------------------ loading


def _str_or_none(value: object) -> bool:
    return value is None or isinstance(value, str)


def _require(condition: bool) -> None:
    if not condition:
        raise CompareInputError("invalid_structure")


def _check_course(raw: object) -> dict[str, Any]:
    _require(isinstance(raw, dict))
    assert isinstance(raw, dict)
    course = raw.get("course")
    _require(isinstance(course, dict))
    assert isinstance(course, dict)
    cid = course.get("id")
    _require(isinstance(cid, str) and cid.isascii() and cid.isdecimal())
    _require(isinstance(course.get("code"), str) and isinstance(course.get("name"), str))
    sources = raw.get("sources")
    _require(isinstance(sources, dict))
    assert isinstance(sources, dict)
    for source in SOURCES:
        state = sources.get(source)
        _require(isinstance(state, dict))
        assert isinstance(state, dict)
        _require(state.get("status") in {"success", "failed", "not_requested"})
        _require(_str_or_none(state.get("completeness")))
        records = raw.get(_RECORD_KEYS[source])
        _require(isinstance(records, list))
        assert isinstance(records, list)
        for record in records:
            _require(isinstance(record, dict))
            assert isinstance(record, dict)
            if source == "assignments":
                _require(isinstance(record.get("id"), str) and isinstance(record.get("name"), str))
                _require(
                    all(
                        _str_or_none(record.get(k))
                        for k in ("due_date", "submission_status", "score")
                    )
                )
            elif source == "grades":
                _require(isinstance(record.get("label"), str))
                _require(
                    all(
                        _str_or_none(record.get(k))
                        for k in ("displayed_points", "displayed_grade", "displayed_weight")
                    )
                )
            else:
                _require(
                    isinstance(record.get("announcement_id"), str)
                    and isinstance(record.get("title"), str)
                    and _str_or_none(record.get("body"))
                )
            # Records must belong to the course that contains them.
            _require(record.get("course_id", cid) == cid)
    return raw


def validate_snapshot_document(document: object) -> dict[str, Any]:
    """Validate the supported v1 snapshot shape without echoing any content."""
    _require(isinstance(document, dict))
    assert isinstance(document, dict)
    version = document.get("schema_version")
    if type(version) is not int or version != SUPPORTED_SNAPSHOT_SCHEMA:
        raise CompareInputError("unsupported_schema")
    # Reject another d2l-cli view (e.g. a grades overview) that shares the version.
    _require("kind" not in document)
    _require(isinstance(document.get("generated_at"), str))
    _require(type(document.get("partial")) is bool)
    requested = document.get("requested_sources")
    _require(isinstance(requested, list) and all(s in SOURCES for s in requested))
    courses = document.get("courses")
    _require(isinstance(courses, list))
    assert isinstance(courses, list)
    if len(courses) > MAX_COURSES:
        raise CompareInputError("too_many_records")
    total = 0
    seen: set[str] = set()
    for entry in courses:
        _check_course(entry)
        cid = entry["course"]["id"]
        _require(cid not in seen)
        seen.add(cid)
        total += sum(len(entry[key]) for key in _RECORD_KEYS.values())
        if total > MAX_RECORDS:
            raise CompareInputError("too_many_records")
    return document


def load_snapshot_document(path: Path) -> dict[str, Any]:
    """Read one explicit regular file (bounded) and validate it as a snapshot."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        raise CompareInputError("file_unreadable") from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise CompareInputError("not_a_regular_file")
    if info.st_size > MAX_INPUT_BYTES:
        raise CompareInputError("file_too_large")
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError:
        raise CompareInputError("file_unreadable") from None
    if len(raw) > MAX_INPUT_BYTES:
        raise CompareInputError("file_too_large")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        # Windows PowerShell `>` redirection writes UTF-16; ask for UTF-8 instead.
        raise CompareInputError("unsupported_encoding_utf16")

    def reject_constant(_: str) -> Any:
        raise ValueError

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        text = raw.decode("utf-8-sig")
        document = json.loads(text, parse_constant=reject_constant, object_pairs_hook=unique_keys)
    except UnicodeDecodeError:
        raise CompareInputError("invalid_encoding") from None
    except (ValueError, RecursionError):
        raise CompareInputError("malformed_json") from None
    return validate_snapshot_document(document)


# ----------------------------------------------------------------- comparing


def _clean(value: object) -> str | None:
    if value is None or not isinstance(value, str):
        return None
    flat = sanitize_plain_text(value, preserve_lines=False)
    return flat if len(flat) <= VALUE_LIMIT else flat[: VALUE_LIMIT - 1].rstrip() + "…"


def _course_ref(course: dict[str, Any]) -> dict[str, Any]:
    return {"id": course["id"], "code": _clean(course["code"]), "name": _clean(course["name"])}


def _side(document: dict[str, Any]) -> dict[str, Any]:
    return {
        "generated_at": _clean(document["generated_at"]),
        "partial": document["partial"],
        "requested_sources": list(document["requested_sources"]),
        "course_count": len(document["courses"]),
    }


def _group(records: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(record[key], []).append(record)
    return grouped


def _field_changes(
    old: dict[str, Any], new: dict[str, Any], fields: tuple[str, ...], opaque: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for field in fields:
        if old.get(field) != new.get(field):
            changes.append(
                {"field": field, "old": _clean(old.get(field)), "new": _clean(new.get(field))}
            )
    for field in opaque:  # long text: report that it changed, not its content
        if old.get(field) != new.get(field):
            changes.append({"field": field, "changed": True})
    return changes


def _absent_status(old_state: dict[str, Any], new_state: dict[str, Any]) -> tuple[str, str]:
    proven = (
        old_state.get("completeness") == _STRONGEST_COVERAGE
        and new_state.get("completeness") == _STRONGEST_COVERAGE
    )
    if proven:
        return "not_observed", "absent_from_newer_read_with_boundary_evidence"
    return "unknown_due_to_incomplete_source", "coverage_not_proven_complete"


def _compare_source(
    source: str,
    old_entry: dict[str, Any],
    new_entry: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    old_state = old_entry["sources"][source]
    new_state = new_entry["sources"][source]
    meta: dict[str, Any] = {
        "old_status": old_state["status"],
        "new_status": new_state["status"],
        "old_completeness": _clean(old_state.get("completeness")),
        "new_completeness": _clean(new_state.get("completeness")),
    }
    if "failed" in (old_state["status"], new_state["status"]):
        meta.update(comparison="unknown_due_to_incomplete_source", reason="source_failed")
        return meta, []
    if "not_requested" in (old_state["status"], new_state["status"]):
        meta.update(comparison="unsupported", reason="source_not_requested_in_both_exports")
        return meta, []

    old_records = old_entry[_RECORD_KEYS[source]]
    new_records = new_entry[_RECORD_KEYS[source]]
    absent, absent_reason = _absent_status(old_state, new_state)
    old_cover = old_state.get("completeness") == _STRONGEST_COVERAGE
    changes: list[dict[str, Any]] = []
    unchanged = 0

    def appeared(key: dict[str, Any], label: str | None) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "source": source,
            "status": "newly_observed",
            "key": key,
            "label": label,
        }
        if not old_cover:
            entry["note"] = "earlier read did not prove complete coverage; may have pre-existed"
        return entry

    def missing(key: dict[str, Any], label: str | None) -> dict[str, Any]:
        return {
            "source": source,
            "status": absent,
            "reason": absent_reason,
            "key": key,
            "label": label,
        }

    def ambiguous(key: dict[str, Any], label: str | None, old_n: int, new_n: int) -> dict[str, Any]:
        return {
            "source": source,
            "status": "ambiguous",
            "reason": "duplicate_identity",
            "key": key,
            "label": label,
            "old_count": old_n,
            "new_count": new_n,
        }

    id_key, label_key, fields, opaque = _SPECS[source]

    old_groups = _group(old_records, id_key)
    new_groups = _group(new_records, id_key)
    for identity in sorted(old_groups.keys() | new_groups.keys()):
        old_rows = old_groups.get(identity, [])
        new_rows = new_groups.get(identity, [])
        key = {("label" if source == "grades" else "id"): _clean(identity)}
        if len(old_rows) > 1 or len(new_rows) > 1:
            first = (new_rows or old_rows)[0]
            changes.append(
                ambiguous(key, _clean(first.get(label_key)), len(old_rows), len(new_rows))
            )
        elif not old_rows:
            changes.append(appeared(key, _clean(new_rows[0].get(label_key))))
        elif not new_rows:
            changes.append(missing(key, _clean(old_rows[0].get(label_key))))
        else:
            diff = _field_changes(old_rows[0], new_rows[0], fields, opaque)
            if diff:
                changes.append(
                    {
                        "source": source,
                        "status": "changed",
                        "key": key,
                        "label": _clean(new_rows[0].get(label_key)),
                        "fields": diff,
                    }
                )
            else:
                unchanged += 1
    meta.update(
        comparison="compared",
        old_record_count=len(old_records),
        new_record_count=len(new_records),
        unchanged_count=unchanged,
    )
    return meta, changes


def compare_snapshots(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Compare two validated snapshot documents deterministically."""
    old_courses = {c["course"]["id"]: c for c in old["courses"]}
    new_courses = {c["course"]["id"]: c for c in new["courses"]}
    summary = {
        "changed": 0,
        "newly_observed": 0,
        "not_observed": 0,
        "ambiguous": 0,
        "unknown_due_to_incomplete_source": 0,
        "unsupported": 0,
    }
    courses: list[dict[str, Any]] = []
    for cid in sorted(old_courses.keys() | new_courses.keys()):
        o, n = old_courses.get(cid), new_courses.get(cid)
        if o is None or n is None:
            present = n if o is None else o
            assert present is not None
            status = "newly_observed" if o is None else "not_observed"
            summary[status] += 1
            courses.append(
                {
                    "course": _course_ref(present["course"]),
                    "presence": "only_in_newer" if o is None else "only_in_older",
                    "status": status,
                    "note": "course selection may differ between exports; not evidence of "
                    "enrollment change",
                    "sources": {},
                    "changes": [],
                }
            )
            continue
        sources: dict[str, Any] = {}
        changes: list[dict[str, Any]] = []
        for source in SOURCES:
            meta, found = _compare_source(source, o, n)
            sources[source] = meta
            changes.extend(found)
            if meta["comparison"] in ("unknown_due_to_incomplete_source", "unsupported"):
                summary[meta["comparison"]] += 1
            for entry in found:
                summary[entry["status"]] += 1
        courses.append(
            {
                "course": _course_ref(n["course"]),
                "presence": "both",
                "sources": sources,
                "changes": changes,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "snapshot_comparison",
        "old": _side(old),
        "new": _side(new),
        "evidence_notes": [
            "Comparison is between two saved exports, not a verified provider history.",
            "not_observed is not deleted; incomplete or failed sources are never read as empty.",
            "Grade items have no provider identity: repeated labels are ambiguous, and a "
            "changed displayed grade is not an official final-grade change.",
            "Due dates are provider-displayed wall-clock values without a verified timezone.",
        ],
        "summary": summary,
        "courses": courses,
    }


# ----------------------------------------------------------------- rendering


def _shown(value: str | None) -> str:
    return "unknown" if value is None else value


def render_comparison_text(result: dict[str, Any]) -> str:
    """Bounded, inert text rendering (all values were sanitized when compared)."""
    lines = ["Snapshot comparison (offline; two saved exports)"]
    for label in ("old", "new"):
        side = result[label]
        lines.append(
            f"{label}: generated {side['generated_at']}; partial={str(side['partial']).lower()}; "
            f"{side['course_count']} course(s)"
        )
    summary = result["summary"]
    lines.append("Summary: " + "; ".join(f"{k}={v}" for k, v in summary.items()))
    lines.extend(f"Note: {note}" for note in result["evidence_notes"])
    lines.append("")
    budget = TEXT_LINE_LIMIT
    omitted = 0
    for course in result["courses"]:
        ref = course["course"]
        head = f"{ref['id']} {ref['code']} - {ref['name']}"
        if course["presence"] != "both":
            lines.append(f"{head}: {course['status']} ({course['presence']}); {course['note']}")
            continue
        lines.append(head)
        for source, meta in course["sources"].items():
            if meta["comparison"] != "compared":
                lines.append(
                    f"  {source}: {meta['comparison']} ({meta['reason']}; "
                    f"old={meta['old_status']}, new={meta['new_status']})"
                )
            else:
                lines.append(
                    f"  {source}: compared; {meta['unchanged_count']} unchanged "
                    f"(old {meta['old_record_count']}, new {meta['new_record_count']} records)"
                )
        for change in course["changes"]:
            if budget <= 0:
                omitted += 1
                continue
            budget -= 1
            who = change["label"] if change["label"] is not None else "(no label)"
            detail = ""
            if change["status"] == "changed":
                parts = [
                    f"{f['field']} changed"
                    if f.get("changed")
                    else f"{f['field']}: {_shown(f['old'])} -> {_shown(f['new'])}"
                    for f in change["fields"]
                ]
                detail = "; " + "; ".join(parts)
            elif change["status"] == "ambiguous":
                detail = f"; old x{change['old_count']}, new x{change['new_count']} (not compared)"
            elif change.get("reason"):
                detail = f"; {change['reason']}"
            lines.append(f"  [{change['status']}] {change['source']}: {who}{detail}")
    if omitted:
        lines.append(f"... {omitted} more change(s) omitted from text; use --json for all.")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- summary

SUMMARY_COURSE_LIMIT = 20
_DIFFERENCE_STATUSES = ("changed", "newly_observed", "not_observed")
_UNCERTAIN_STATUSES = ("ambiguous", "unknown_due_to_incomplete_source")


def summarize_comparison(result: dict[str, Any]) -> dict[str, Any]:
    """Digest of an existing comparison result; adds no new comparison logic.

    Everything is derived from ``result`` (already sanitized and bounded), so the summary
    can never be more certain than the comparison it condenses.
    """
    by_source: dict[str, dict[str, int]] = {
        s: {k: 0 for k in (*_DIFFERENCE_STATUSES, *_UNCERTAIN_STATUSES)} for s in SOURCES
    }
    affected: list[str] = []
    incomparable: list[dict[str, str]] = []
    course_level = 0
    for course in result["courses"]:
        ref = course["course"]
        label = f"{ref['id']} {_shown(ref['code'])}"
        touched = False
        if course["presence"] != "both":
            course_level += 1
            touched = True
        for source, meta in course["sources"].items():
            if meta["comparison"] != "compared":
                incomparable.append(
                    {"course": label, "source": source, "reason": str(meta["reason"])}
                )
        for change in course["changes"]:
            by_source[change["source"]][change["status"]] += 1
            touched = touched or change["status"] in (*_DIFFERENCE_STATUSES, *_UNCERTAIN_STATUSES)
        if touched:
            affected.append(label)
    totals = {
        status: sum(counts[status] for counts in by_source.values())
        for status in (*_DIFFERENCE_STATUSES, *_UNCERTAIN_STATUSES)
    }
    differences = sum(totals[s] for s in _DIFFERENCE_STATUSES) + course_level
    uncertain = bool(
        incomparable
        or totals["ambiguous"]
        or totals["unknown_due_to_incomplete_source"]
        or totals["not_observed"]
    )
    return {
        "differences_observed": differences,
        "course_level_differences": course_level,
        "by_status": totals,
        "by_source": by_source,
        "courses_affected": affected,
        "incomparable_sources": incomparable,
        "contains_uncertainty": uncertain,
    }


def render_summary_text(result: dict[str, Any]) -> str:
    """Concise, inert digest. Bounded: at most ``SUMMARY_COURSE_LIMIT`` course labels."""
    digest = summarize_comparison(result)
    old, new = result["old"], result["new"]
    lines = [
        "Snapshot comparison summary (offline; two saved exports)",
        f"old: generated {old['generated_at']}; partial={str(old['partial']).lower()}; "
        f"{old['course_count']} course(s)",
        f"new: generated {new['generated_at']}; partial={str(new['partial']).lower()}; "
        f"{new['course_count']} course(s)",
    ]
    totals = digest["by_status"]
    n = digest["differences_observed"]
    if n:
        lines.append(
            f"Differences observed: {n} (changed {totals['changed']}, newly observed "
            f"{totals['newly_observed']}, not observed in newer {totals['not_observed']}"
            + (
                f", course-level {digest['course_level_differences']}"
                if digest["course_level_differences"]
                else ""
            )
            + ")."
        )
        for source in SOURCES:
            counts = digest["by_source"][source]
            parts = [
                f"{counts[k]} {k.replace('_', ' ')}" for k in (*_DIFFERENCE_STATUSES,) if counts[k]
            ]
            if parts:
                lines.append(f"  {source}: " + ", ".join(parts))
    else:
        lines.append("Differences observed: 0 in the sources that could be compared.")
    if totals["unknown_due_to_incomplete_source"]:
        lines.append(
            f"Missing from the newer export but not provably removed (coverage not proven "
            f"complete): {totals['unknown_due_to_incomplete_source']}."
        )
    if totals["ambiguous"]:
        lines.append(
            f"Ambiguous (repeated identity, not compared by value): {totals['ambiguous']}."
        )
    affected = digest["courses_affected"]
    if affected:
        shown = affected[:SUMMARY_COURSE_LIMIT]
        more = len(affected) - len(shown)
        lines.append(
            f"Courses affected ({len(affected)}): "
            + ", ".join(shown)
            + (f", and {more} more" if more else "")
        )
    incomparable = digest["incomparable_sources"]
    if incomparable:
        lines.append(f"Could not be compared ({len(incomparable)} source comparison(s)):")
        for entry in incomparable[:SUMMARY_COURSE_LIMIT]:
            lines.append(f"  {entry['course']} {entry['source']}: {entry['reason']}")
        if len(incomparable) > SUMMARY_COURSE_LIMIT:
            lines.append(f"  ... and {len(incomparable) - SUMMARY_COURSE_LIMIT} more")
    lines.append(
        "Uncertainty: "
        + (
            "yes - some sources failed, were not requested, or lack complete-coverage evidence; "
            "a record missing from the newer export is not proof it was deleted."
            if digest["contains_uncertainty"]
            else "none flagged by the saved evidence (still not a verified provider history)."
        )
    )
    lines.append(
        "Displayed grade strings are not official grade calculations. Run without --summary "
        "for every change."
    )
    return "\n".join(lines) + "\n"
