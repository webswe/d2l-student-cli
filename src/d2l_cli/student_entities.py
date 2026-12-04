"""Deterministic, bounded entity reads from an already validated saved snapshot."""

from __future__ import annotations

from collections import Counter
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import MAX_COURSES, MAX_RECORDS, compare_snapshots
from d2l_cli.snapshot_history import comparison_events
from d2l_cli.student_review import (
    _COVERAGE,
    ReviewInputError,
    _instant,
    _safe,
    _saved_error_code,
    check_order,
)
from d2l_cli.student_situation import _displayed_date
from d2l_cli.text_search import normalize_search_text, validate_search_text

KIND_SEARCH = "student_academic_entity_search"
KIND_LOOKUP = "student_academic_assignment_lookup"
MAX_PAGE = 100
DEFAULT_PAGE = 20
MAX_OFFSET = MAX_RECORDS + MAX_COURSES - 1
_COMPLETE = "below_page_size_boundary"


def _id(value: str) -> bool:
    return bool(value) and len(value) <= 32 and value.isascii() and value.isdecimal()


def _course(entry: dict[str, Any]) -> dict[str, str | None]:
    raw = entry["course"]
    return {"id": raw["id"], "code": _safe(raw["code"]), "name": _safe(raw["name"])}


def _source(entry: dict[str, Any]) -> dict[str, Any]:
    state = entry["sources"]["assignments"]
    status = state["status"]
    return {
        "status": status,
        "completeness": state.get("completeness")
        if status == "success" and state.get("completeness") in _COVERAGE
        else None,
        "error_code": _saved_error_code(state.get("error_code")) if status == "failed" else None,
        "observed_count": len(entry["assignments"]) if status == "success" else None,
    }


def _assignment(entry: dict[str, Any], row: dict[str, Any], ambiguous: bool) -> dict[str, Any]:
    status, calendar = _displayed_date(row.get("due_date"))
    return {
        "course": _course(entry),
        "id": row["id"],
        "title": _safe(row["name"]),
        "displayed_due_date": _safe(row.get("due_date")),
        "displayed_calendar_date": calendar,
        "due_date_status": status,
        "observed_submission_status": _safe(row.get("submission_status")),
        "identity_ambiguous": ambiguous,
        "academic_completion_verified": False,
    }


def render_entities(payload: dict[str, Any], *, markdown: bool = False) -> str:
    """Render only bounded sanitized fields; saved text remains inert."""
    esc = inert_markdown_text if markdown else terminal_field
    lines = [
        ("# Offline academic entity search" if markdown else "Offline academic entity search")
        if payload["kind"] == KIND_SEARCH
        else ("# Offline assignment lookup" if markdown else "Offline assignment lookup"),
        f"Saved capture: {esc(payload['snapshot']['generated_at'])}",
    ]
    if payload["kind"] == KIND_SEARCH:
        lines.append(
            f"Matches: {payload['matching_count']}; returned: {payload['returned_count']}; "
            f"before: {payload['omitted_before']}; after: {payload['omitted_after']}."
        )
        for item in payload["items"]:
            course = item["course"] if item["kind"] == "course" else item["assignment"]["course"]
            if item["kind"] == "course":
                lines.append(
                    f"Course {esc(course['id'])}: {esc(course['code'])} {esc(course['name'])}"
                )
            else:
                record = item["assignment"]
                lines.append(
                    f"Assignment {esc(course['id'])}/{esc(record['id'])}: {esc(record['title'])}"
                )
    else:
        lines.append(f"Status: {payload['status']}.")
        if payload["record"] is not None:
            record = payload["record"]
            lines.append(f"Observed: {esc(record['title'])}")
            lines.append(f"Displayed due: {esc(record['displayed_due_date'] or 'unknown')}")
    lines.append(
        "Saved evidence only; provider totals, origin and academic completion are unverified."
    )
    return "\n".join(lines) + "\n"


def _selected(document: dict[str, Any], course_id: str | None) -> list[dict[str, Any]]:
    selected = [
        entry
        for entry in document["courses"]
        if course_id is None or entry["course"]["id"] == course_id
    ]
    if course_id is not None and not selected:
        raise ReviewInputError("course_not_found")
    return sorted(selected, key=lambda e: (e["course"]["code"].casefold(), e["course"]["id"]))


def _validate_page(limit: int, offset: int) -> None:
    if (
        type(limit) is not int
        or type(offset) is not int
        or not 1 <= limit <= MAX_PAGE
        or not 0 <= offset <= MAX_OFFSET
    ):
        raise ValueError("invalid_pagination")


def _matches(query: str, value: str, strategy: str) -> bool:
    normalized = normalize_search_text(value)
    return normalized == query if strategy == "exact" else query in normalized


def search_json(
    document: dict[str, Any],
    *,
    query: str,
    kind: str = "all",
    strategy: str = "contains",
    course_id: str | None = None,
    limit: int = DEFAULT_PAGE,
    offset: int = 0,
) -> dict[str, Any]:
    """Search every selected saved record before applying the result page."""
    _instant(document["generated_at"])
    _validate_page(limit, offset)
    if kind not in {"all", "course", "assignment"} or strategy not in {"exact", "contains"}:
        raise ValueError("invalid_search_options")
    if course_id is not None and not _id(course_id):
        raise ValueError("invalid_course_id")
    try:
        folded = validate_search_text(query)
    except ValueError:
        raise ValueError("invalid_search_text") from None
    selected = _selected(document, course_id)
    if any(not _id(entry["course"]["id"]) for entry in selected):
        raise ReviewInputError("unsupported_course_id")
    if kind in {"all", "assignment"} and any(
        not _id(row["id"])
        for entry in selected
        if entry["sources"]["assignments"]["status"] == "success"
        for row in entry["assignments"]
    ):
        raise ReviewInputError("unsupported_assignment_id")
    hits: list[
        tuple[
            tuple[str, str, str, str, int],
            dict[str, Any],
            dict[str, Any] | None,
            list[str],
            bool,
        ]
    ] = []
    evidence: list[dict[str, Any]] = []
    for entry in selected:
        ref = _course(entry)
        cid = entry["course"]["id"]
        if kind in {"all", "course"}:
            fields = [
                field
                for field in ("id", "code", "name")
                if (
                    cid == query
                    if field == "id"
                    else _matches(folded, entry["course"][field], strategy)
                )
            ]
            if fields:
                hits.append(
                    (
                        ("course", entry["course"]["code"].casefold(), cid, "", 0),
                        entry,
                        None,
                        fields,
                        False,
                    )
                )
        if kind in {"all", "assignment"}:
            source = _source(entry)
            matched = 0
            if source["status"] == "success":
                identities = Counter(row["id"] for row in entry["assignments"])
                for index, row in enumerate(entry["assignments"]):
                    fields = [
                        field
                        for field in ("id", "title")
                        if (
                            row["id"] == query
                            if field == "id"
                            else _matches(folded, row["name"], strategy)
                        )
                    ]
                    if fields:
                        matched += 1
                        hits.append(
                            (
                                (
                                    "assignment",
                                    entry["course"]["code"].casefold(),
                                    cid,
                                    row["id"],
                                    index,
                                ),
                                entry,
                                row,
                                fields,
                                identities[row["id"]] != 1,
                            )
                        )
            evidence.append(
                {
                    "course": ref,
                    "assignments": {
                        **source,
                        "matching_count": matched if source["status"] == "success" else None,
                    },
                }
            )
    hits.sort(key=lambda item: item[0])
    total = len(hits)
    page = [
        (
            {"kind": "course", "course": _course(entry), "matched_fields": fields}
            if row is None
            else {
                "kind": "assignment",
                "assignment": _assignment(entry, row, ambiguous),
                "matched_fields": fields,
            }
        )
        for _, entry, row, fields, ambiguous in hits[offset : offset + limit]
    ]
    uncertain = any(
        e["assignments"]["status"] != "success" or e["assignments"]["completeness"] != _COMPLETE
        for e in evidence
    )
    return {
        "kind": KIND_SEARCH,
        "schema_version": 1,
        "offline": True,
        "snapshot": {
            "generated_at": document["generated_at"],
            "partial": document["partial"],
            "saved_course_count": len(document["courses"]),
            "selected_course_count": len(selected),
        },
        "selection": {
            "query": _safe(query),
            "kind": kind,
            "strategy": strategy,
            "course_id": course_id,
            "limit": limit,
            "offset": offset,
        },
        "source_evidence": evidence,
        "matching_count": total,
        "returned_count": len(page),
        "omitted_before": min(offset, total),
        "omitted_after": max(0, total - offset - len(page)),
        "has_more": offset + len(page) < total,
        "items": page,
        "unknown_evidence": uncertain or document["partial"],
        "provider_totals_verified": False,
        "snapshot_origin_verified": False,
        "academic_completion_verified": False,
    }


def lookup_json(
    document: dict[str, Any],
    *,
    course_id: str,
    assignment_id: str,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return one observed assignment only when its course-scoped ID is unique."""
    _instant(document["generated_at"])
    if not _id(course_id) or not _id(assignment_id):
        raise ValueError("invalid_entity_id")
    if previous is not None:
        check_order(previous, document)
    entry = next((e for e in document["courses"] if e["course"]["id"] == course_id), None)
    if entry is None:
        state = "unknown_course"
        source = None
        matches: list[dict[str, Any]] = []
    else:
        source = _source(entry)
        matches = (
            [row for row in entry["assignments"] if row["id"] == assignment_id]
            if source["status"] == "success"
            else []
        )
        state = (
            "failed_source"
            if source["status"] == "failed"
            else "unrequested_source"
            if source["status"] == "not_requested"
            else "ambiguous_identity"
            if len(matches) > 1
            else "unique_observed_match"
            if matches
            else "successfully_empty_source"
            if not entry["assignments"]
            else "no_matching_record"
        )
    history: dict[str, Any] | None = None
    if previous is not None:
        compared = compare_snapshots(previous, document)
        selected_comparison = next(
            (c for c in compared["courses"] if c["course"]["id"] == course_id), None
        )
        events = [
            event
            for event in comparison_events(compared)
            if event["course"]["id"] == course_id
            and event["source"] == "assignments"
            and event["key"] == {"id": assignment_id}
        ]
        source_comparison = (
            selected_comparison["sources"].get("assignments")
            if selected_comparison is not None and selected_comparison["presence"] == "both"
            else None
        )
        history = {
            "previous_generated_at": previous["generated_at"],
            "same_origin_verified": False,
            "course_presence": selected_comparison["presence"] if selected_comparison else None,
            "source_comparison": source_comparison,
            "events": events,
            "event_count": len(events),
            "incomparable": source_comparison is None
            or source_comparison["comparison"] != "compared",
        }
    return {
        "kind": KIND_LOOKUP,
        "schema_version": 1,
        "offline": True,
        "snapshot": {"generated_at": document["generated_at"], "partial": document["partial"]},
        "selection": {"course_id": course_id, "assignment_id": assignment_id},
        "status": state,
        "course": _course(entry) if entry is not None else None,
        "assignment_source": source,
        "matching_count": len(matches)
        if source is not None and source["status"] == "success"
        else None,
        "record": _assignment(entry, matches[0], False)
        if entry is not None and len(matches) == 1
        else None,
        "comparison": history,
        "provider_totals_verified": False,
        "snapshot_origin_verified": False,
        "academic_completion_verified": False,
    }
