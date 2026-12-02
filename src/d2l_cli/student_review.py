"""Bounded offline academic review of saved snapshot documents.

This module only transforms validated documents. File access and comparison use
the existing snapshot loader and comparison engine at the CLI boundary.
"""

from __future__ import annotations

import re
from datetime import datetime
from itertools import islice
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.snapshot_compare import SOURCES, compare_snapshots, summarize_comparison
from d2l_cli.snapshot_history import comparison_events

DEFAULT_ITEMS = 5
MAX_ITEMS = 100
MAX_CHANGES = 200
RECORD_KEYS = {
    "assignments": "assignments",
    "grades": "grade_items",
    "announcements": "announcements",
}
DATE_NOTE = (
    "Due dates are saved displayed timezone-naive wall-clock values; "
    "no current-time comparison was made."
)
GRADE_NOTE = (
    "Grades are observed display strings, not calculated grades. "
    "Grade labels have no verified stable identity."
)
ORIGIN_NOTE = "Snapshot v1 does not verify provider origin; same-origin continuity is unverified."
_UNSAFE_SCHEME = re.compile(r"(?i)\b(?:javascript|data|vbscript):\S+")
_ERROR_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}\Z")
_COVERAGE = {"below_page_size_boundary", "potentially_truncated", "unknown"}


class ReviewInputError(ValueError):
    """A fixed input error that contains no path or document content."""


def _safe(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return terminal_field(omit_urls(_UNSAFE_SCHEME.sub("[URL omitted]", value)))


def _saved_error_code(value: object) -> str:
    if isinstance(value, str) and _ERROR_CODE.fullmatch(value):
        return value
    return "invalid_saved_error_code"


def _instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip())
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
    except (ValueError, OverflowError):
        raise ReviewInputError("invalid_timestamp") from None
    return parsed


def check_order(previous: dict[str, Any], current: dict[str, Any]) -> None:
    """Require two unambiguous aware timestamps in the requested order."""
    old = _instant(previous["generated_at"])
    new = _instant(current["generated_at"])
    if old >= new:
        raise ReviewInputError("snapshots_not_chronological")


def _recognized_due(value: object) -> bool:
    if not isinstance(value, str) or "T" not in value:
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is None


def _due_key(record: dict[str, Any], index: int) -> tuple[bool, str, int]:
    due = record.get("due_date")
    recognized = _recognized_due(due)
    return (not recognized, due if recognized and isinstance(due, str) else "", index)


def _record(source: str, index: int, raw: dict[str, Any], show_grades: bool) -> dict[str, Any]:
    if source == "assignments":
        due = raw.get("due_date")
        recognized = _recognized_due(due)
        return {
            "index": index,
            "id": _safe(raw["id"]),
            "title": _safe(raw["name"]),
            "due_date": _safe(due) if recognized else None,
            "due_date_recognized": recognized,
            "submission_status": _safe(raw.get("submission_status")),
        }
    if source == "grades":
        return {
            "index": index,
            "label": _safe(raw["label"]),
            "displayed_grade": _safe(raw.get("displayed_grade")) if show_grades else None,
            "displayed_points": _safe(raw.get("displayed_points")) if show_grades else None,
        }
    return {"index": index, "id": _safe(raw["announcement_id"]), "title": _safe(raw["title"])}


def review_json(
    current: dict[str, Any],
    *,
    previous: dict[str, Any] | None = None,
    course_ids: tuple[str, ...] = (),
    sources: tuple[str, ...] = SOURCES,
    items_per_course: int = DEFAULT_ITEMS,
    show_grades: bool = False,
    group_by: str = "course",
) -> dict[str, Any]:
    """Select saved records without changing their original coverage evidence."""
    if not 1 <= items_per_course <= MAX_ITEMS or group_by not in {"course", "date"}:
        raise ValueError("invalid review options")
    _instant(current["generated_at"])
    if previous is not None:
        check_order(previous, current)
    selected = [
        entry
        for entry in current["courses"]
        if not course_ids or entry["course"]["id"] in course_ids
    ]
    if course_ids and set(course_ids) - {entry["course"]["id"] for entry in selected}:
        raise ReviewInputError("course_not_found")
    selected.sort(key=lambda entry: (entry["course"]["code"].casefold(), entry["course"]["id"]))
    courses: list[dict[str, Any]] = []
    totals = {
        source: {
            "observed": 0,
            "matching": 0,
            "shown": 0,
            "omitted_by_limit": 0,
            "successful": 0,
            "failed": 0,
            "not_requested": 0,
        }
        for source in sources
    }
    incomplete = bool(current["partial"])
    for entry in selected:
        ref = entry["course"]
        states: dict[str, Any] = {}
        for source in sources:
            state = entry["sources"][source]
            status = state["status"]
            if status == "success":
                raw = entry[RECORD_KEYS[source]]
                ordered = (
                    sorted(enumerate(raw), key=lambda pair: _due_key(pair[1], pair[0]))
                    if source == "assignments" and group_by == "date"
                    else enumerate(raw)
                )
                records = [
                    _record(source, index, item, show_grades)
                    for index, item in islice(ordered, items_per_course)
                ]
                observed: int | None = len(raw)
                omitted: int | None = len(raw) - len(records)
                if state.get("completeness") != "below_page_size_boundary":
                    incomplete = True
                totals[source]["observed"] += len(raw)
                totals[source]["matching"] += len(raw)
                totals[source]["shown"] += len(records)
                totals[source]["omitted_by_limit"] += len(raw) - len(records)
            else:
                records = []
                observed = omitted = None
                incomplete = True
            totals[source][
                {"success": "successful", "failed": "failed", "not_requested": "not_requested"}[
                    status
                ]
            ] += 1
            states[source] = {
                "status": status,
                "completeness": (
                    state.get("completeness")
                    if status == "success" and state.get("completeness") in _COVERAGE
                    else None
                ),
                "error_code": _saved_error_code(state.get("error_code"))
                if status == "failed"
                else None,
                "observed_count": observed,
                "matching_count": observed,
                "shown_count": len(records),
                "omitted_by_limit": omitted,
                "records": records,
            }
        courses.append(
            {
                "course": {"id": ref["id"], "code": _safe(ref["code"]), "name": _safe(ref["name"])},
                "sources": states,
            }
        )
    payload: dict[str, Any] = {
        "kind": "student_academic_review",
        "schema_version": 1,
        "offline": True,
        "snapshot": {
            "generated_at": _safe(current["generated_at"]),
            "saved_course_count": len(current["courses"]),
            "selected_course_count": len(courses),
            "requested_sources": list(current["requested_sources"]),
            "partial": current["partial"],
        },
        "selection": {
            "course_ids": list(course_ids),
            "sources": list(sources),
            "items_per_course": items_per_course,
            "group_by": group_by,
            "grade_values_requested": show_grades,
        },
        "totals": totals,
        "courses": courses,
        "incomplete_evidence": incomplete,
        "provider_totals_verified": False,
        "date_note": DATE_NOTE,
        "grade_note": GRADE_NOTE,
        "origin_note": ORIGIN_NOTE,
        "announcement_note": "Saved listing titles only; no body or read state is shown.",
        "comparison": None,
    }
    if previous is not None:
        compared = compare_snapshots(previous, current)
        picked_ids = set(course_ids) if course_ids else None
        compared["courses"] = [
            {
                **entry,
                "sources": {
                    name: meta for name, meta in entry["sources"].items() if name in sources
                },
                "changes": [change for change in entry["changes"] if change["source"] in sources],
            }
            for entry in compared["courses"]
            if picked_ids is None or entry["course"]["id"] in picked_ids
        ]
        digest = summarize_comparison(compared)
        digest["courses_affected"] = [_safe(label) for label in digest["courses_affected"]]
        digest["incomparable_sources"] = [
            {**entry, "course": _safe(entry["course"])} for entry in digest["incomparable_sources"]
        ]
        events: list[dict[str, Any]] = []
        change_count = 0
        for event in comparison_events(compared):
            change_count += 1
            if len(events) < MAX_CHANGES:
                safe_event = {
                    **event,
                    "course": {**event["course"], "code": _safe(event["course"]["code"])},
                    "label": _safe(event["label"]),
                    "key": (
                        {key: _safe(value) for key, value in event["key"].items()}
                        if event["key"] is not None
                        else None
                    ),
                }
                events.append(safe_event)
        payload["comparison"] = {
            "previous_generated_at": _safe(previous["generated_at"]),
            "current_generated_at": _safe(current["generated_at"]),
            "summary": digest,
            "changes": events,
            "changes_omitted_by_limit": max(0, change_count - MAX_CHANGES),
            "same_origin_verified": False,
            "note": (
                "Observed differences between saved files, not a verified institution audit log."
            ),
        }
        incomplete = incomplete or digest["contains_uncertainty"]
        payload["incomplete_evidence"] = incomplete
    return payload


def render_review(payload: dict[str, Any], *, markdown: bool = False) -> str:
    """Render bounded, inert text or Markdown from the JSON envelope."""
    esc = inert_markdown_text if markdown else terminal_field
    lines = [
        "# Offline student academic review" if markdown else "Offline student academic review",
        "",
    ]
    snap = payload["snapshot"]
    lines.extend(
        [
            f"Captured: {snap['generated_at']}",
            f"Courses: {snap['selected_course_count']} selected of "
            f"{snap['saved_course_count']} saved",
            f"Sources requested when captured: {', '.join(snap['requested_sources']) or 'none'}",
            "Counts are observed saved records, not verified provider totals.",
            "",
        ]
    )
    for entry in payload["courses"]:
        ref = entry["course"]
        title = f"{esc(ref['code'])} — {esc(ref['name'])} ({ref['id']})"
        lines.extend([f"## {title}" if markdown else title, ""])
        for source in payload["selection"]["sources"]:
            state = entry["sources"][source]
            status = state["status"]
            if status == "failed":
                lines.append(f"- {source}: read failed ({esc(state['error_code'])}); count unknown")
                continue
            if status == "not_requested":
                lines.append(f"- {source}: not requested when captured; count unknown")
                continue
            lines.append(
                f"- {source}: {state['shown_count']} shown of {state['observed_count']} observed; "
                f"{state['omitted_by_limit']} omitted; completeness "
                f"{esc(state['completeness']) or 'unknown'}"
            )
            for record in state["records"]:
                if source == "assignments":
                    due = (
                        esc(record["due_date"])
                        if record["due_date"] is not None
                        else "date not recognized"
                    )
                    detail = (
                        f"{esc(record['title'])} [id {esc(record['id'])}] | "
                        f"displayed due: {due} | "
                        f"displayed status: {esc(record['submission_status']) or 'unknown'}"
                    )
                elif source == "grades":
                    detail = f"{esc(record['label'])} [saved position {record['index']}]"
                    if payload["selection"]["grade_values_requested"]:
                        detail += (
                            f" | displayed grade: {esc(record['displayed_grade']) or 'unknown'}"
                            f" | displayed points: {esc(record['displayed_points']) or 'unknown'}"
                        )
                else:
                    detail = esc(record["title"]) or "unknown"
                lines.append(f"  - {detail}")
        lines.append("")
    comparison = payload["comparison"]
    if comparison is not None:
        lines.extend(
            [
                "## Observed changes" if markdown else "Observed changes",
                f"Previous capture: {comparison['previous_generated_at']}",
                f"Current capture: {comparison['current_generated_at']}",
                f"Differences observed: {comparison['summary']['differences_observed']}",
            ]
        )
        for entry in comparison["summary"]["incomparable_sources"][:MAX_CHANGES]:
            lines.append(
                f"- Could not compare {esc(entry['course'])} {entry['source']}: {entry['reason']}"
            )
        for event in comparison["changes"]:
            ref = event["course"]
            label = esc(event["label"]) if event["label"] is not None else "course selection"
            if event["status"] == "changed":
                fields = ", ".join(
                    f"{field.replace('_', ' ')} changed" for field in event["fields"]
                )
                description = fields or "displayed fields changed"
            elif event["status"] == "newly_observed":
                description = "newly observed in this snapshot"
            elif event["status"] == "not_observed":
                description = "not observed in current snapshot; this does not establish deletion"
            elif event["status"] == "ambiguous":
                description = "ambiguous identity; values not compared"
            else:
                description = "not observed; completeness is insufficient to establish absence"
            lines.append(f"- {esc(ref['code'])} {label}: {description}")
        if comparison["changes_omitted_by_limit"]:
            lines.append(
                f"- {comparison['changes_omitted_by_limit']} more changes omitted by limit"
            )
        lines.extend([comparison["note"], ""])
    lines.extend(
        [
            payload["date_note"],
            payload["grade_note"],
            payload["announcement_note"],
            payload["origin_note"],
        ]
    )
    return "\n".join(lines).rstrip() + "\n"
