"""Bounded offline academic observations for a controlled subprocess consumer.

This composes the validated snapshot, existing review metadata and comparison
events. Dates are compared only as displayed calendar dates, never as instants.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import SOURCES, compare_snapshots, summarize_comparison
from d2l_cli.snapshot_history import comparison_events
from d2l_cli.student_review import ReviewInputError, _safe, check_order, review_json

MAX_ITEMS = 100
DEFAULT_ITEMS = 20


def _displayed_date(value: str | None) -> tuple[str, str | None]:
    if value is None:
        return "missing", None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return "unrecognized", None
    if parsed.tzinfo is not None or "T" not in value:
        return "unrecognized", None
    return "recognized_naive", parsed.date().isoformat()


def _event_id(old_stamp: str, new_stamp: str, event: dict[str, Any]) -> str:
    # This identifies a value-free observation in a pair of saved captures. It
    # does not authenticate either file or encode hidden grade values.
    basis = {
        "old": old_stamp,
        "new": new_stamp,
        "course_id": event["course"]["id"],
        "source": event["source"],
        "status": event["status"],
        "key": event["key"],
        "fields": event["fields"],
    }
    encoded = json.dumps(basis, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def situation_json(
    current: dict[str, Any],
    *,
    previous: dict[str, Any] | None = None,
    course_ids: tuple[str, ...] = (),
    due_from: str | None = None,
    due_to: str | None = None,
    due_kind: str = "any",
    limit: int = DEFAULT_ITEMS,
    show_grades: bool = False,
) -> dict[str, Any]:
    """Compose one saved academic situation without another read or domain model."""
    if not 1 <= limit <= MAX_ITEMS or due_kind not in {"any", "recognized", "unrecognized"}:
        raise ValueError("invalid situation options")
    try:
        start = date.fromisoformat(due_from) if due_from is not None else None
        end = date.fromisoformat(due_to) if due_to is not None else None
    except ValueError:
        raise ReviewInputError("invalid_date_range") from None
    if (
        (start is not None and start.isoformat() != due_from)
        or (end is not None and end.isoformat() != due_to)
        or (start is not None and end is not None and start > end)
        or (due_kind == "unrecognized" and (start is not None or end is not None))
    ):
        raise ReviewInputError("invalid_date_range")
    if previous is not None:
        check_order(previous, current)
    review = review_json(current, course_ids=course_ids, items_per_course=1)
    selected_ids = {entry["course"]["id"] for entry in review["courses"]}
    selected = [entry for entry in current["courses"] if entry["course"]["id"] in selected_ids]
    selected.sort(key=lambda e: (e["course"]["code"].casefold(), e["course"]["id"]))

    # Keep references while selecting and sorting. Sanitizing only the bounded
    # preview avoids copying thousands of large provider strings unnecessarily.
    assignment_candidates: list[
        tuple[
            tuple[bool, str, str, str, int], dict[str, Any], dict[str, Any], str, str | None, bool
        ]
    ] = []
    grade_candidates: list[tuple[str, str, int, dict[str, Any], dict[str, Any], bool]] = []
    announcement_candidates: list[tuple[str, str, int, dict[str, Any], dict[str, Any], bool]] = []
    first_day = start.isoformat() if start is not None else None
    last_day = end.isoformat() if end is not None else None
    observed = {name: 0 for name in SOURCES}
    date_counts = {name: 0 for name in ("recognized_naive", "missing", "unrecognized")}
    for entry in selected:
        ref = entry["course"]
        course_ref = {"id": ref["id"], "code": _safe(ref["code"]), "name": _safe(ref["name"])}
        if entry["sources"]["assignments"]["status"] == "success":
            rows = entry["assignments"]
            observed["assignments"] += len(rows)
            identities = Counter(row["id"] for row in rows)
            for index, row in enumerate(rows):
                date_status, displayed = _displayed_date(row.get("due_date"))
                date_counts[date_status] += 1
                if due_kind == "recognized" and displayed is None:
                    continue
                if due_kind == "unrecognized" and displayed is not None:
                    continue
                if first_day is not None and (displayed is None or displayed < first_day):
                    continue
                if last_day is not None and (displayed is None or displayed > last_day):
                    continue
                assignment_candidates.append(
                    (
                        (
                            displayed is None,
                            row.get("due_date", "") if displayed else "",
                            ref["id"],
                            row["id"],
                            index,
                        ),
                        course_ref,
                        row,
                        date_status,
                        displayed,
                        identities[row["id"]] != 1,
                    )
                )
        if entry["sources"]["grades"]["status"] == "success":
            rows = entry["grade_items"]
            observed["grades"] += len(rows)
            labels = Counter(row["label"] for row in rows)
            for index, row in enumerate(rows):
                grade_candidates.append(
                    (ref["id"], row["label"], index, course_ref, row, labels[row["label"]] != 1)
                )
        if entry["sources"]["announcements"]["status"] == "success":
            rows = entry["announcements"]
            observed["announcements"] += len(rows)
            identities = Counter(row["announcement_id"] for row in rows)
            for index, row in enumerate(rows):
                announcement_candidates.append(
                    (
                        ref["id"],
                        row["announcement_id"],
                        index,
                        course_ref,
                        row,
                        identities[row["announcement_id"]] != 1,
                    )
                )
    assignment_candidates.sort(key=lambda item: item[0])
    grade_candidates.sort(key=lambda item: item[:3])
    announcement_candidates.sort(key=lambda item: item[:3])
    assignments = [
        {
            "course": course_ref,
            "id": _safe(row["id"]),
            "identity_ambiguous": ambiguous,
            "title": _safe(row["name"]),
            "displayed_due_date": _safe(row.get("due_date")) if displayed else None,
            "displayed_calendar_date": displayed,
            "due_date_status": date_status,
            "observed_submission_status": _safe(row.get("submission_status")),
        }
        for _, course_ref, row, date_status, displayed, ambiguous in assignment_candidates[:limit]
    ]
    grades = [
        {
            "course": course_ref,
            "label": _safe(row["label"]),
            "identity_ambiguous": ambiguous,
            "displayed_grade": _safe(row.get("displayed_grade")) if show_grades else None,
            "displayed_points": _safe(row.get("displayed_points")) if show_grades else None,
        }
        for _, _, _, course_ref, row, ambiguous in grade_candidates[:limit]
    ]
    announcements = [
        {
            "course": course_ref,
            "id": _safe(row["announcement_id"]),
            "identity_ambiguous": ambiguous,
            "title": _safe(row["title"]),
        }
        for _, _, _, course_ref, row, ambiguous in announcement_candidates[:limit]
    ]
    matching = {
        "assignments": len(assignment_candidates),
        "grades": len(grade_candidates),
        "announcements": len(announcement_candidates),
    }
    records = {
        "assignments": assignments,
        "grades": grades,
        "announcements": announcements,
    }
    sources = [
        {
            "course": item["course"],
            "sources": {
                name: {
                    key: item["sources"][name][key]
                    for key in ("status", "completeness", "error_code", "observed_count")
                }
                for name in SOURCES
            },
        }
        for item in review["courses"]
    ]
    comparison: dict[str, Any] | None = None
    if previous is not None:
        compared = compare_snapshots(previous, current)
        if course_ids:
            compared["courses"] = [
                item for item in compared["courses"] if item["course"]["id"] in selected_ids
            ]
        events: list[dict[str, Any]] = []
        event_count = 0
        for event in comparison_events(compared):
            event_count += 1
            if len(events) < limit:
                events.append(event)
        transitions = [
            {
                "course_id": item["course"]["id"],
                "source": name,
                "previous_status": meta["old_status"],
                "current_status": meta["new_status"],
                "previous_completeness": meta["old_completeness"],
                "current_completeness": meta["new_completeness"],
                "comparison": meta["comparison"],
            }
            for item in compared["courses"]
            if item["presence"] == "both"
            for name, meta in item["sources"].items()
            if meta["old_status"] != meta["new_status"]
            or meta["old_completeness"] != meta["new_completeness"]
        ]
        comparison = {
            "previous_generated_at": _safe(previous["generated_at"]),
            "same_origin_verified": False,
            "summary": summarize_comparison(compared),
            "event_count": event_count,
            "events_omitted_by_limit": event_count - len(events),
            "events": [
                {
                    **event,
                    "observation_id": _event_id(
                        previous["generated_at"], current["generated_at"], event
                    ),
                }
                for event in events
            ],
            "source_evidence_transitions": transitions,
        }
    return {
        "kind": "student_academic_situation",
        "schema_version": 1,
        "offline": True,
        "snapshot": review["snapshot"],
        "selection": {
            "course_ids": list(course_ids),
            "due_from": due_from,
            "due_to": due_to,
            "due_kind": due_kind,
            "limit": limit,
            "grade_values_requested": show_grades,
        },
        "sources": sources,
        "observed_counts": observed,
        "due_date_counts": date_counts,
        "records": {
            name: {
                "matching_count": matching[name],
                "shown_count": len(rows),
                "omitted_by_limit": matching[name] - len(rows),
                "items": rows,
            }
            for name, rows in records.items()
        },
        "comparison": comparison,
        "incomplete_evidence": review["incomplete_evidence"]
        or (comparison is not None and comparison["summary"]["contains_uncertainty"]),
        "provider_totals_verified": False,
        "snapshot_origin_verified": False,
        "academic_completion_verified": False,
        "date_note": (
            "Date filters use the provider-displayed calendar date of timezone-naive due values. "
            "Date bounds, when used, are supplied by the caller. "
            "No host clock or timezone is used. "
            "Earlier dates do not prove an assignment is overdue or unsubmitted."
        ),
    }


def render_situation(payload: dict[str, Any], *, markdown: bool = False) -> str:
    """Small human summary; JSON carries the detailed grounded records."""
    esc = inert_markdown_text if markdown else terminal_field
    snap = payload["snapshot"]
    lines = ["# Offline academic situation" if markdown else "Offline academic situation", ""]
    lines += [
        f"Captured: {snap['generated_at']}",
        f"Courses: {snap['selected_course_count']} selected of {snap['saved_course_count']} saved",
        "Saved observations only; provider totals, institution origin and academic "
        "completion are unverified.",
        payload["date_note"],
        "",
    ]
    for item in payload["sources"]:
        ref = item["course"]
        lines.append(f"{esc(ref['code'])} ({ref['id']}): {esc(ref['name'])}")
        for source in SOURCES:
            state = item["sources"][source]
            count = state["observed_count"]
            observed = count if count is not None else "unknown"
            lines.append(
                f"- {source}: {state['status']}; observed {observed}; "
                f"completeness {state['completeness'] or 'unknown'}"
            )
    lines.append("")
    for source in SOURCES:
        section = payload["records"][source]
        lines.append(
            f"{source}: showing {section['shown_count']} of {section['matching_count']} matching; "
            f"{section['omitted_by_limit']} omitted"
        )
        for item in section["items"]:
            title = item.get("title", item.get("label"))
            suffix = ""
            if source == "assignments":
                suffix = (
                    f"; displayed due {item['displayed_due_date'] or item['due_date_status']}"
                    f"; displayed status {esc(item['observed_submission_status'])}"
                )
            elif source == "grades" and payload["selection"]["grade_values_requested"]:
                suffix = (
                    f"; displayed grade {esc(item['displayed_grade'])}"
                    f"; displayed points {esc(item['displayed_points'])}"
                )
            lines.append(f"- {esc(item['course']['code'])}: {esc(title)}{suffix}")
    if payload["comparison"] is not None:
        change = payload["comparison"]
        lines += [
            "",
            f"Comparison events: {change['event_count']}; "
            f"{change['events_omitted_by_limit']} omitted. Same origin unverified.",
        ]
    return "\n".join(lines).rstrip() + "\n"
