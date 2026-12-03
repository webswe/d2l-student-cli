"""Concise offline packet and data-readiness views over validated snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import SOURCES
from d2l_cli.student_review import (
    DATE_NOTE,
    GRADE_NOTE,
    ORIGIN_NOTE,
    _safe,
    check_order,
    review_json,
)


def packet_json(
    current: dict[str, Any],
    *,
    previous: dict[str, Any] | None = None,
    course_ids: tuple[str, ...] = (),
    sources: tuple[str, ...] = SOURCES,
    items_per_course: int = 5,
    show_grades: bool = False,
) -> dict[str, Any]:
    """Reorganize the existing bounded review into a cross-course planning packet."""
    review = review_json(
        current,
        previous=previous,
        course_ids=course_ids,
        sources=sources,
        items_per_course=items_per_course,
        show_grades=show_grades,
        group_by="date",
    )
    sections: dict[str, list[dict[str, Any]]] = {source: [] for source in sources}
    overview: list[dict[str, Any]] = []
    raw_courses = {entry["course"]["id"]: entry for entry in current["courses"]}
    for entry in review["courses"]:
        ref = entry["course"]
        overview.append(
            {
                "course": ref,
                "sources": {
                    source: {
                        key: entry["sources"][source][key]
                        for key in (
                            "status",
                            "completeness",
                            "observed_count",
                            "shown_count",
                            "omitted_by_limit",
                        )
                    }
                    for source in sources
                },
            }
        )
        for source in sources:
            for record in entry["sources"][source]["records"]:
                item = {"course": ref, **record}
                if source == "assignments":
                    due = raw_courses[ref["id"]]["assignments"][record["index"]].get("due_date")
                    item["displayed_due_date"] = _safe(due)
                sections[source].append(item)
    if "assignments" in sections:
        sections["assignments"].sort(
            key=lambda item: (
                not item["due_date_recognized"],
                datetime.fromisoformat(item["due_date"])
                if item["due_date_recognized"]
                else datetime.max,
                item["course"]["id"],
                item["index"],
            )
        )
    return {
        "kind": "student_academic_packet",
        "schema_version": 1,
        "offline": True,
        "snapshot": review["snapshot"],
        "selection": review["selection"],
        "totals": review["totals"],
        "course_overview": overview,
        "sections": sections,
        "comparison": review["comparison"],
        "incomplete_evidence": review["incomplete_evidence"],
        "provider_totals_verified": False,
        "notes": [
            DATE_NOTE,
            GRADE_NOTE,
            ORIGIN_NOTE,
            "Snapshot origin and provider totals are unverified; saved reads may be incomplete.",
            "Announcements have no verified read state or chronology.",
            "Observed differences do not verify creation, deletion, completion, "
            "or institutional history.",
        ],
    }


def workflow_json(
    current: dict[str, Any], *, previous: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Describe local evidence without reading any other file or invoking providers."""
    if previous is not None:
        check_order(previous, current)
    review = review_json(current, items_per_course=1)
    return workflow_from_review(review, previous_supplied=previous is not None)


def workflow_from_review(
    review: dict[str, Any], *, previous_supplied: bool = False
) -> dict[str, Any]:
    """Compose readiness from an existing bounded review."""
    readiness: dict[str, dict[str, Any]] = {}
    for source in SOURCES:
        total = review["totals"][source]
        if not review["courses"]:
            state = "no_courses"
        elif total["successful"] and total["observed"]:
            state = "available"
        elif total["successful"]:
            state = "empty_observation"
        elif total["failed"]:
            state = "failed"
        else:
            state = "not_requested"
        readiness[source] = {
            "state": state,
            "successful_reads": total["successful"],
            "failed_reads": total["failed"],
            "unrequested_reads": total["not_requested"],
            "observed_count": total["observed"] if total["successful"] else None,
            "partial": bool(total["failed"] or total["not_requested"]),
            "complete": all(
                entry["sources"][source]["status"] == "success"
                and entry["sources"][source]["completeness"] == "below_page_size_boundary"
                for entry in review["courses"]
            )
            and bool(review["courses"]),
        }
    actions = ["d2l snapshot inspect CURRENT.json"]
    if any(readiness[source]["successful_reads"] for source in SOURCES):
        actions.append("d2l student packet CURRENT.json")
    for source in SOURCES:
        if readiness[source]["state"] in {"available", "empty_observation"}:
            actions.append(f"d2l student packet CURRENT.json --source {source}")
    if previous_supplied:
        actions.append("d2l student packet CURRENT.json --previous PREVIOUS.json")
        actions.append("d2l snapshot compare PREVIOUS.json CURRENT.json")
    return {
        "kind": "student_workflow_plan",
        "schema_version": 1,
        "offline": True,
        "snapshot": review["snapshot"],
        "readiness": readiness,
        "historical": {
            "state": "available" if previous_supplied else "previous_required",
            "same_origin_verified": False if previous_supplied else None,
        },
        "suggested_commands": actions,
        "incomplete_evidence": review["incomplete_evidence"],
        "notes": [
            "Commands are templates; replace file placeholders explicitly.",
            "Local readiness does not verify provider health, totals, or snapshot origin.",
        ],
    }


def render_packet(payload: dict[str, Any], *, markdown: bool = False) -> str:
    """Render bounded records in cross-course sections with inert Markdown."""
    esc = inert_markdown_text if markdown else terminal_field
    snap = payload["snapshot"]
    lines = [
        "# Academic packet" if markdown else "Academic packet",
        "",
        f"Captured: {snap['generated_at']}",
        f"Courses: {snap['selected_course_count']} selected of {snap['saved_course_count']} saved",
        f"Requested sources: {', '.join(snap['requested_sources']) or 'none'}",
        "Counts are observed saved records; provider totals are unverified.",
        "",
        "## Course overview" if markdown else "Course overview",
    ]
    for entry in payload["course_overview"]:
        ref = entry["course"]
        parts = []
        for source, state in entry["sources"].items():
            count = state["observed_count"]
            parts.append(
                f"{source}: {count if count is not None else state['status']}"
                f" ({state['completeness'] or 'coverage unknown'})"
            )
        lines.append(f"- {esc(ref['code'])} {esc(ref['name'])} ({ref['id']}): " + "; ".join(parts))
    for source, heading in (
        ("assignments", "Assignment planning"),
        ("grades", "Grade items"),
        ("announcements", "Announcements"),
    ):
        if source not in payload["sections"]:
            continue
        lines.extend(["", f"## {heading}" if markdown else heading])
        records = payload["sections"][source]
        if not records:
            lines.append("No saved records shown; inspect source status above.")
        for record in records:
            prefix = f"- {esc(record['course']['code'])}: "
            if source == "assignments":
                due = (
                    esc(record["displayed_due_date"])
                    if record["due_date_recognized"]
                    else (
                        f"{esc(record['displayed_due_date'])} (unrecognized)"
                        if record["displayed_due_date"]
                        else "date not recognized"
                    )
                )
                lines.append(
                    prefix + f"{esc(record['title'])} [id {esc(record['id'])}] | "
                    f"displayed due: {due} | displayed status: "
                    f"{esc(record['submission_status']) or 'unknown'}"
                )
            elif source == "grades":
                line = prefix + f"{esc(record['label'])} [saved position {record['index']}]"
                if payload["selection"]["grade_values_requested"]:
                    line += (
                        f" | displayed grade: {esc(record['displayed_grade']) or 'unknown'}"
                        f" | displayed points: {esc(record['displayed_points']) or 'unknown'}"
                    )
                lines.append(line)
            else:
                lines.append(prefix + (esc(record["title"]) or "unknown"))
        total = payload["totals"][source]
        lines.append(
            f"{total['shown']} shown; {total['omitted_by_limit']} omitted by limit; "
            f"{total['failed']} failed reads; {total['not_requested']} unrequested reads."
        )
    comparison = payload["comparison"]
    if comparison is not None:
        lines.extend(
            [
                "",
                "## Observed changes" if markdown else "Observed changes",
                f"Earlier capture: {comparison['previous_generated_at']}",
                f"{comparison['summary']['differences_observed']} differences observed; "
                f"{comparison['changes_omitted_by_limit']} events omitted by limit.",
            ]
        )
        for event in comparison["changes"]:
            label = esc(event["label"]) or "course selection"
            fields = ", ".join(event["fields"])
            lines.append(
                f"- {esc(event['course']['code'])} {label}: {event['status']}"
                + (f" ({fields})" if fields else "")
            )
        for item in comparison["summary"]["incomparable_sources"][:200]:
            lines.append(
                f"- Incomparable: {esc(item['course'])} {item['source']} ({item['reason']})"
            )
    lines.extend(["", "Evidence and limitations:"] + [f"- {note}" for note in payload["notes"]])
    return "\n".join(lines) + "\n"


def render_workflow(payload: dict[str, Any], *, markdown: bool = False) -> str:
    lines = ["# Offline workflow readiness" if markdown else "Offline workflow readiness", ""]
    for source, state in payload["readiness"].items():
        observed = state["observed_count"] if state["observed_count"] is not None else "unknown"
        lines.append(
            f"- {source}: {state['state']}; {state['successful_reads']} successful, "
            f"{state['failed_reads']} failed, {state['unrequested_reads']} unrequested; "
            f"{observed} observed"
        )
    lines.extend([f"- historical: {payload['historical']['state']}", "", "Suggested commands:"])
    lines.extend(f"- {command}" for command in payload["suggested_commands"])
    lines.extend(["", *payload["notes"]])
    return "\n".join(lines) + "\n"
