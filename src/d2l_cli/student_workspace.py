"""Pure, bounded composition of validated offline academic and manual planning data."""

from __future__ import annotations

from datetime import date
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import SOURCES
from d2l_cli.student_review import _safe, review_json
from d2l_cli.student_workflows import workflow_from_review
from d2l_cli.study_board import PRIORITIES, STATES, BoardError, _target, reconcile

_STATE_ORDER = ("in_progress", "todo", "deferred", "done")
_PRIORITY_ORDER = {"high": 0, "normal": 1, "low": 2}


def plan_json(
    board: dict[str, Any],
    *,
    state: str | None = None,
    priority: str | None = None,
    course_id: str | None = None,
    kind: str | None = None,
    target_from: str | None = None,
    target_to: str | None = None,
    limit: int = 50,
    show_notes: bool = False,
) -> dict[str, Any]:
    """Order actions by manual state, priority and explicit personal target date."""
    if state is not None and state not in STATES:
        raise BoardError("invalid_state")
    if priority is not None and priority not in PRIORITIES:
        raise BoardError("invalid_priority")
    if kind is not None and kind not in {"assignment", "personal"}:
        raise BoardError("invalid_kind")
    if course_id is not None and (not course_id.isascii() or not course_id.isdecimal()):
        raise BoardError("invalid_course_id")
    if any(value is not None and not _target(value) for value in (target_from, target_to)):
        raise BoardError("invalid_target_date")
    if target_from is not None and target_to is not None and target_from > target_to:
        raise BoardError("invalid_date_range")
    if not 1 <= limit <= 200:
        raise BoardError("invalid_limit")
    actions = board["actions"]
    counts: dict[str, Any] = {
        "total_actions": len(actions),
        "by_state": {name: sum(a["state"] == name for a in actions) for name in STATES},
        "by_priority": {name: sum(a["priority"] == name for a in actions) for name in PRIORITIES},
        "with_target_date": sum(a["target_date"] is not None for a in actions),
        "without_target_date": sum(a["target_date"] is None for a in actions),
        "assignment_linked": sum(a["assignment"] is not None for a in actions),
        "standalone_personal": sum(a["assignment"] is None for a in actions),
    }
    counts["personal_planning_progress_percent"] = (
        round(100 * counts["by_state"]["done"] / len(actions), 1) if actions else 0.0
    )
    selected = [
        action
        for action in actions
        if (state is None or action["state"] == state)
        and (priority is None or action["priority"] == priority)
        and (
            course_id is None
            or action["assignment"] is not None
            and action["assignment"]["course_id"] == course_id
        )
        and (kind is None or (action["assignment"] is None) == (kind == "personal"))
        and (
            target_from is None
            or action["target_date"] is not None
            and action["target_date"] >= target_from
        )
        and (
            target_to is None
            or action["target_date"] is not None
            and action["target_date"] <= target_to
        )
    ]
    selected.sort(
        key=lambda a: (
            _STATE_ORDER.index(a["state"]),
            _PRIORITY_ORDER[a["priority"]],
            a["target_date"] is None,
            a["target_date"] or date.max.isoformat(),
            a["id"],
        )
    )
    shown = []
    for action in selected[:limit]:
        ref = action["assignment"]
        shown.append(
            {
                "id": action["id"],
                "title": _safe(action["title"]),
                "manual_state": action["state"],
                "manual_priority": action["priority"],
                "personal_target_date": action["target_date"],
                "note": _safe(action["note"]) if show_notes else None,
                "note_present": action["note"] is not None,
                "kind": "assignment" if ref is not None else "personal",
                "course_id": ref["course_id"] if ref is not None else None,
                "course_code": _safe(ref["course_code"]) if ref is not None else None,
                "provider_due_date": _safe(ref["due_date"]) if ref is not None else None,
            }
        )
    return {
        "kind": "student_study_plan",
        "schema_version": 1,
        "offline": True,
        "board_id": board["board_id"],
        "revision": board["revision"],
        "counts": counts,
        "selection": {
            "state": state,
            "priority": priority,
            "course_id": course_id,
            "kind": kind,
            "target_from": target_from,
            "target_to": target_to,
            "limit": limit,
            "notes_shown": show_notes,
        },
        "matching_actions": len(selected),
        "shown_actions": len(shown),
        "omitted_by_limit": len(selected) - len(shown),
        "actions": shown,
        "planning_state_manual": True,
        "provider_progress_verified": False,
        "same_origin_verified": False,
    }


def workspace_json(
    current: dict[str, Any],
    *,
    board: dict[str, Any] | None = None,
    previous: dict[str, Any] | None = None,
    course_limit: int = 20,
    action_limit: int = 20,
    show_grades: bool = False,
) -> dict[str, Any]:
    if not 1 <= course_limit <= 100 or not 1 <= action_limit <= 200:
        raise BoardError("invalid_limit")
    review = review_json(current, previous=previous, items_per_course=1, show_grades=show_grades)
    readiness = workflow_from_review(review, previous_supplied=previous is not None)
    courses = []
    for entry in review["courses"][:course_limit]:
        courses.append(
            {
                "course": entry["course"],
                "grade_preview": [
                    {"label": item["label"], "displayed_grade": item["displayed_grade"]}
                    for item in entry["sources"]["grades"]["records"][:1]
                ]
                if show_grades
                else [],
                "sources": {
                    source: {
                        key: entry["sources"][source][key]
                        for key in ("status", "completeness", "observed_count", "error_code")
                    }
                    for source in SOURCES
                },
            }
        )
    board_summary = None
    if board is not None:
        plan = plan_json(board, limit=action_limit)
        linked = reconcile(
            board, current, limit=200, require_newer=False, include_status_counts=True
        )
        board_summary = {
            "board_id": board["board_id"],
            "revision": board["revision"],
            "source_generated_at": board["source"]["generated_at"],
            "same_origin_verified": False,
            "revision_lineage_verified": False,
            "counts": plan["counts"],
            "matching_actions": plan["matching_actions"],
            "shown_actions": plan["shown_actions"],
            "omitted_by_limit": plan["omitted_by_limit"],
            "actions": plan["actions"],
            "linked_observation_counts": linked["status_counts"],
            "linked_observations_shown": min(len(linked["observations"]), action_limit),
            "linked_observations_omitted": max(0, linked["observed_references"] - action_limit),
            "linked_observations": [
                {
                    key: item[key]
                    for key in (
                        "action_id",
                        "course_id",
                        "provider_id",
                        "manual_state",
                        "status",
                        "source_status",
                        "source_completeness",
                    )
                }
                for item in linked["observations"][:action_limit]
            ],
        }
    comparison = None
    if review["comparison"] is not None:
        raw = review["comparison"]
        comparison = {
            "previous_generated_at": raw["previous_generated_at"],
            "differences_observed": raw["summary"]["differences_observed"],
            "incomparable_sources": raw["summary"]["incomparable_sources"][:20],
            "incomparable_sources_omitted": max(
                0, len(raw["summary"]["incomparable_sources"]) - 20
            ),
            "changes": [
                {key: event[key] for key in ("course", "source", "status", "label", "fields")}
                for event in raw["changes"][:20]
            ],
            "changes_omitted_by_limit": raw["changes_omitted_by_limit"]
            + max(0, len(raw["changes"]) - 20),
            "same_origin_verified": False,
        }
    return {
        "kind": "student_workspace",
        "schema_version": 1,
        "offline": True,
        "snapshot": review["snapshot"],
        "totals": review["totals"],
        "readiness": {
            source: {
                **{
                    key: value
                    for key, value in readiness["readiness"][source].items()
                    if key != "complete"
                },
                "all_saved_reads_below_page_boundary": readiness["readiness"][source]["complete"],
            }
            for source in SOURCES
        },
        "courses": courses,
        "courses_shown": len(courses),
        "courses_omitted_by_limit": len(review["courses"]) - len(courses),
        "board": board_summary,
        "comparison": comparison,
        "incomplete_evidence": review["incomplete_evidence"],
        "provider_totals_verified": False,
        "snapshot_origin_verified": False,
        "grade_values_requested": show_grades,
        "suggested_commands": [
            "d2l snapshot inspect CURRENT.json",
            "d2l student packet CURRENT.json",
            "d2l study create CURRENT.json --output BOARD.json"
            if board is None
            else "d2l study plan BOARD.json",
            "d2l snapshot compare PREVIOUS.json CURRENT.json"
            if previous is not None
            else "d2l guide snapshots",
        ],
    }


def render_plan(payload: dict[str, Any], *, markdown: bool = False) -> str:
    esc = inert_markdown_text if markdown else terminal_field
    counts = payload["counts"]
    lines = [
        "# Personal study plan" if markdown else "Personal study plan",
        "",
        f"Board {payload['board_id']} revision {payload['revision']}",
        f"{counts['total_actions']} manual actions; "
        f"{counts['with_target_date']} with personal target dates",
        f"Personal planning progress: "
        f"{counts['personal_planning_progress_percent']}% manually done",
        "Priorities, states and target dates are manually chosen; provider progress is unverified.",
        "Personal notes: shown by request."
        if payload["selection"]["notes_shown"]
        else "Personal notes: hidden by default.",
    ]
    for state in _STATE_ORDER:
        group = [a for a in payload["actions"] if a["manual_state"] == state]
        lines.extend(["", f"## {state}" if markdown else state])
        if not group:
            lines.append("No actions shown.")
        for action in group:
            line = (
                f"- {action['id']} {esc(action['title'])} | {action['manual_priority']} | "
                f"personal target: {action['personal_target_date'] or 'none'}"
            )
            if action["course_id"] is not None:
                line += f" | course {action['course_id']} {esc(action['course_code'])}"
            if action["provider_due_date"] is not None:
                line += f" | saved provider due: {esc(action['provider_due_date'])}"
            if action["note_present"]:
                line += (
                    f" | note: {esc(action['note']) if action['note'] is not None else 'hidden'}"
                )
            lines.append(line)
    lines.append(
        f"{payload['shown_actions']} shown; {payload['omitted_by_limit']} omitted by limit."
    )
    return "\n".join(lines) + "\n"


def render_workspace(payload: dict[str, Any], *, markdown: bool = False) -> str:
    esc = inert_markdown_text if markdown else terminal_field
    snap = payload["snapshot"]
    lines = [
        "# Offline student workspace" if markdown else "Offline student workspace",
        "",
        f"Captured: {snap['generated_at']}",
        f"Courses: {snap['selected_course_count']} selected of {snap['saved_course_count']} saved",
        "Counts are observed saved records; provider totals and institution origin are unverified.",
    ]
    for source in SOURCES:
        total = payload["totals"][source]
        ready = payload["readiness"][source]
        lines.append(
            f"{source}: {ready['state']}; {total['observed']} observed; "
            f"{total['successful']} successful, "
            f"{total['failed']} failed, {total['not_requested']} not requested"
        )
    lines.extend(["", "## Saved courses" if markdown else "Saved courses"])
    for entry in payload["courses"]:
        ref = entry["course"]
        lines.append(f"- {ref['id']} {esc(ref['code'])} {esc(ref['name'])}")
        for source, state in entry["sources"].items():
            count = state["observed_count"]
            if state["status"] == "not_requested":
                lines.append(f"  {source}: not requested in this snapshot.")
            elif state["status"] == "failed":
                lines.append(f"  {source}: saved reading failed for this course.")
            elif count == 0:
                lines.append(
                    f"  {source}: none observed in a successful saved read; "
                    f"coverage {state['completeness'] or 'unknown'}"
                )
            else:
                lines.append(
                    f"  {source}: {count} observed in a successful saved read; "
                    f"coverage {state['completeness'] or 'unknown'}"
                )
        for grade in entry["grade_preview"]:
            lines.append(
                f"  saved grade {esc(grade['label'])}: {esc(grade['displayed_grade']) or 'unknown'}"
            )
    lines.append(f"{payload['courses_omitted_by_limit']} courses omitted by limit.")
    board = payload["board"]
    lines.extend(["", "## Personal planning" if markdown else "Personal planning"])
    if board is None:
        lines.append("No board supplied. Create one explicitly to track manual actions.")
    else:
        lines.append(
            f"Board {board['board_id']} revision {board['revision']}; "
            f"{board['counts']['total_actions']} manual actions; "
            f"{board['counts']['with_target_date']} personal target dates."
        )
        lines.append(
            "This board and snapshot have not been verified as originating "
            "from the same institution."
        )
        for status, count in sorted(board["linked_observation_counts"].items()):
            lines.append(f"- Saved assignment association {status}: {count}")
        lines.append(
            f"{board['shown_actions']} actions shown; {board['omitted_by_limit']} omitted."
        )
        for action in board["actions"]:
            lines.append(
                f"- {action['id']} {esc(action['title'])} | manual {action['manual_state']} "
                f"/ {action['manual_priority']} | personal target "
                f"{action['personal_target_date'] or 'none'}"
            )
    if payload["comparison"] is not None:
        comp = payload["comparison"]
        lines.extend(
            [
                "",
                "## Observed changes" if markdown else "Observed changes",
                f"Since {comp['previous_generated_at']}: {comp['differences_observed']} "
                "observed differences; origin unverified.",
            ]
        )
        for change in comp["changes"]:
            lines.append(
                f"- {esc(change['course']['code'])} {esc(change['label'])}: "
                f"{change['status']} ({', '.join(change['fields'])})"
            )
        lines.append(f"{comp['changes_omitted_by_limit']} changes omitted by limit.")
    lines.extend(["", "Next commands:", *[f"- {s}" for s in payload["suggested_commands"]]])
    return "\n".join(lines) + "\n"
