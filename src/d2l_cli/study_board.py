"""Offline personal study boards. Provider observations never change manual state."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.student_review import ReviewInputError, _safe, check_order

KIND = "student_study_board"
MAX_TASKS = 1000
MAX_NOTE = 500
MAX_TITLE = 200
MAX_BOARD_BYTES = 5 * 1024 * 1024
STATES = ("todo", "in_progress", "done", "deferred")
PRIORITIES = ("low", "normal", "high")
_BOARD_KEYS = {
    "kind",
    "schema_version",
    "board_id",
    "created_at",
    "revised_at",
    "revision",
    "parent_sha256",
    "source",
    "actions",
}
_ACTION_KEYS = {"id", "title", "state", "priority", "note", "target_date", "assignment"}
_ASSIGNMENT_KEYS = {
    "course_id",
    "course_code",
    "provider_id",
    "title",
    "due_date",
    "submission_status",
    "source_status",
    "source_completeness",
    "identity_ambiguous",
}
_SOURCE_KEYS = {
    "generated_at",
    "partial",
    "requested_sources",
    "assignment_reads",
    "same_origin_verified",
}
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


class BoardError(ValueError):
    """Fixed error code without paths, notes, or provider text."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _require(condition: bool, code: str = "invalid_board") -> None:
    if not condition:
        raise BoardError(code)


def _uuid(value: object) -> bool:
    if not isinstance(value, str) or not _UUID.fullmatch(value):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _short(value: object, limit: int, *, nullable: bool = False) -> bool:
    if value is None:
        return nullable
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.strip() == value
        and all(ch.isprintable() and ch not in "\r\n" for ch in value)
    )


def _nullable_display(value: object) -> bool:
    return value is None or _short(value, MAX_TITLE)


def _iso(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except ValueError:
        return False


def _target(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def validate_board(value: object) -> dict[str, Any]:
    _require(isinstance(value, dict))
    assert isinstance(value, dict)
    _require(set(value) == _BOARD_KEYS)
    _require(value["kind"] == KIND)
    _require(
        type(value["schema_version"]) is int and value["schema_version"] == 1, "unsupported_schema"
    )
    _require(_uuid(value["board_id"]) and _iso(value["created_at"]) and _iso(value["revised_at"]))
    _require(type(value["revision"]) is int and 1 <= value["revision"] <= 1_000_000)
    _require(
        (value["revision"] == 1 and value["parent_sha256"] is None)
        or (
            value["revision"] > 1
            and isinstance(value["parent_sha256"], str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", value["parent_sha256"]))
        )
    )
    source = value["source"]
    _require(isinstance(source, dict) and set(source) == _SOURCE_KEYS)
    _require(_iso(source["generated_at"]) and type(source["partial"]) is bool)
    _require(
        isinstance(source["requested_sources"], list)
        and len(source["requested_sources"]) <= 3
        and all(
            isinstance(s, str) and s in ("assignments", "grades", "announcements")
            for s in source["requested_sources"]
        )
        and len(set(source["requested_sources"])) == len(source["requested_sources"])
    )
    _require(
        isinstance(source["assignment_reads"], list) and len(source["assignment_reads"]) <= 100
    )
    _require(source["same_origin_verified"] is False)
    seen_courses: set[str] = set()
    for read in source["assignment_reads"]:
        _require(isinstance(read, dict) and set(read) == {"course_id", "status", "completeness"})
        _require(
            isinstance(read["course_id"], str)
            and len(read["course_id"]) <= 100
            and read["course_id"].isascii()
            and read["course_id"].isdecimal()
        )
        _require(read["status"] in ("success", "failed", "not_requested"))
        _require(read["completeness"] is None or _short(read["completeness"], 100))
        _require(read["course_id"] not in seen_courses)
        seen_courses.add(read["course_id"])
    actions = value["actions"]
    _require(isinstance(actions, list) and len(actions) <= MAX_TASKS, "too_many_tasks")
    seen: set[str] = set()
    for action in actions:
        _require(isinstance(action, dict) and set(action) == _ACTION_KEYS)
        _require(_uuid(action["id"]) and action["id"] not in seen)
        seen.add(action["id"])
        _require(
            _short(action["title"], MAX_TITLE)
            and action["state"] in STATES
            and action["priority"] in PRIORITIES
        )
        _require(action["note"] is None or _short(action["note"], MAX_NOTE))
        _require(_target(action["target_date"]))
        ref = action["assignment"]
        if ref is not None:
            _require(isinstance(ref, dict) and set(ref) == _ASSIGNMENT_KEYS)
            _require(
                isinstance(ref["course_id"], str)
                and len(ref["course_id"]) <= 100
                and ref["course_id"].isascii()
                and ref["course_id"].isdecimal()
            )
            _require(
                _short(ref["course_code"], 100)
                and _short(ref["provider_id"], 100)
                and ref["provider_id"].isascii()
                and ref["provider_id"].isdecimal()
            )
            _require(
                _short(ref["title"], MAX_TITLE)
                and _nullable_display(ref["due_date"])
                and _nullable_display(ref["submission_status"])
            )
            _require(
                ref["source_status"] == "success"
                and (ref["source_completeness"] is None or _short(ref["source_completeness"], 100))
            )
            _require(type(ref["identity_ambiguous"]) is bool)
    return value


def _display(value: object, limit: int = MAX_TITLE) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    cleaned = (_safe(value) or "")[:limit].strip()
    return cleaned or None


def create_board(
    snapshot: dict[str, Any],
    *,
    import_assignments: bool = True,
    selected_assignments: tuple[tuple[str, str], ...] | None = None,
) -> dict[str, Any]:
    _require(import_assignments or selected_assignments is None, "conflicting_selection")
    if selected_assignments is not None:
        _require(len(selected_assignments) <= MAX_TASKS, "too_many_tasks")
        _require(len(set(selected_assignments)) == len(selected_assignments), "duplicate_selection")
        _require(
            all(
                len(cid) <= 100
                and cid.isascii()
                and cid.isdecimal()
                and len(aid) <= 100
                and aid.isascii()
                and aid.isdecimal()
                for cid, aid in selected_assignments
            ),
            "invalid_assignment_selection",
        )
    selected = set(selected_assignments) if selected_assignments is not None else None
    reads = []
    counts: dict[tuple[str, str], int] = {}
    for entry in snapshot["courses"]:
        cid = entry["course"]["id"]
        state = entry["sources"]["assignments"]
        reads.append(
            {
                "course_id": cid,
                "status": state["status"],
                "completeness": _display(state.get("completeness"), 100),
            }
        )
        if state["status"] == "success" and import_assignments:
            for record in entry["assignments"]:
                key = (cid, record["id"])
                counts[key] = counts.get(key, 0) + 1
    if selected is not None:
        _require(all(key in counts for key in selected), "unknown_assignment_selection")
        _require(all(counts[key] == 1 for key in selected), "ambiguous_assignment_selection")
    actions: list[dict[str, Any]] = []
    if import_assignments:
        for entry in snapshot["courses"]:
            cid = entry["course"]["id"]
            state = entry["sources"]["assignments"]
            if state["status"] != "success":
                continue
            for record in entry["assignments"]:
                provider_id = record["id"]
                if selected is not None and (cid, provider_id) not in selected:
                    continue
                _require(
                    _short(provider_id, 100) and provider_id.isascii() and provider_id.isdecimal(),
                    "invalid_assignment_identity",
                )
                title = _display(record["name"]) or "Untitled assignment"
                ref = {
                    "course_id": cid,
                    "course_code": _display(entry["course"]["code"], 100) or "Unknown course",
                    "provider_id": provider_id,
                    "title": title,
                    "due_date": _display(record.get("due_date")),
                    "submission_status": _display(record.get("submission_status")),
                    "source_status": "success",
                    "source_completeness": _display(state.get("completeness"), 100),
                    "identity_ambiguous": counts[(cid, provider_id)] != 1,
                }
                actions.append(
                    {
                        "id": str(uuid4()),
                        "title": title,
                        "state": "todo",
                        "priority": "normal",
                        "note": None,
                        "target_date": None,
                        "assignment": ref,
                    }
                )
                _require(len(actions) <= MAX_TASKS, "too_many_tasks")
    now = datetime.now(UTC).isoformat()
    board = {
        "kind": KIND,
        "schema_version": 1,
        "board_id": str(uuid4()),
        "created_at": now,
        "revised_at": now,
        "revision": 1,
        "parent_sha256": None,
        "source": {
            "generated_at": snapshot["generated_at"],
            "partial": snapshot["partial"],
            "requested_sources": list(snapshot["requested_sources"]),
            "assignment_reads": reads,
            "same_origin_verified": False,
        },
        "actions": actions,
    }
    return validate_board(board)


def load_board(path: Path) -> tuple[dict[str, Any], str]:
    raw = load_local_json_bytes(path, MAX_BOARD_BYTES, "board_too_large")
    return validate_board(parse_local_json(raw)), hashlib.sha256(raw).hexdigest()


def load_local_json_bytes(path: Path, limit: int, too_large_code: str) -> bytes:
    """Read one named, bounded regular file without exposing its path or contents."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):
        raise BoardError("file_unreadable") from None
    _require(stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode), "not_a_regular_file")
    _require(info.st_size <= limit, too_large_code)
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            _require(
                stat.S_ISREG(opened.st_mode)
                and (opened.st_dev, opened.st_ino) == (info.st_dev, info.st_ino),
                "file_changed",
            )
            raw = handle.read(info.st_size + 1)
    except OSError:
        raise BoardError("file_unreadable") from None
    _require(len(raw) == info.st_size, "file_changed")
    _require(len(raw) <= limit, too_large_code)
    return raw


def parse_local_json(raw: bytes) -> Any:
    """Parse strict UTF-8 JSON with unique keys and finite numbers only."""

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        value = json.loads(
            raw.decode("utf-8"),
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError()),
            object_pairs_hook=unique_keys,
        )
    except (UnicodeError, ValueError, RecursionError):
        raise BoardError("malformed_json") from None
    return value


def encode_board(board: dict[str, Any]) -> bytes:
    validate_board(board)
    raw = (json.dumps(board, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
    _require(len(raw) <= MAX_BOARD_BYTES, "board_too_large")
    return raw


def revise(board: dict[str, Any], parent_sha256: str) -> dict[str, Any]:
    result = copy.deepcopy(board)
    result["revision"] += 1
    result["revised_at"] = datetime.now(UTC).isoformat()
    result["parent_sha256"] = parent_sha256
    return result


def add_action(
    board: dict[str, Any],
    parent_sha256: str,
    title: str,
    *,
    priority: str = "normal",
    note: str | None = None,
    target_date: str | None = None,
) -> dict[str, Any]:
    _require(_short(title, MAX_TITLE), "invalid_title")
    _require(priority in PRIORITIES, "invalid_priority")
    _require(note is None or _short(note, MAX_NOTE), "invalid_note")
    _require(_target(target_date), "invalid_target_date")
    _require(len(board["actions"]) < MAX_TASKS, "too_many_tasks")
    result = revise(board, parent_sha256)
    result["actions"].append(
        {
            "id": str(uuid4()),
            "title": title,
            "state": "todo",
            "priority": priority,
            "note": note,
            "target_date": target_date,
            "assignment": None,
        }
    )
    return validate_board(result)


def update_action(
    board: dict[str, Any],
    parent_sha256: str,
    task_id: str,
    *,
    state: str | None = None,
    priority: str | None = None,
    note: str | None = None,
    clear_note: bool = False,
    target_date: str | None = None,
    clear_target_date: bool = False,
) -> dict[str, Any]:
    _require(state is None or state in STATES, "invalid_state")
    _require(priority is None or priority in PRIORITIES, "invalid_priority")
    _require(note is None or _short(note, MAX_NOTE), "invalid_note")
    _require(target_date is None or _target(target_date), "invalid_target_date")
    _require(
        not (note is not None and clear_note)
        and not (target_date is not None and clear_target_date),
        "conflicting_changes",
    )
    _require(
        any(
            (
                state is not None,
                priority is not None,
                note is not None,
                clear_note,
                target_date is not None,
                clear_target_date,
            )
        ),
        "no_change_requested",
    )
    result = revise(board, parent_sha256)
    matches = [a for a in result["actions"] if a["id"] == task_id]
    _require(len(matches) == 1, "unknown_task")
    action = matches[0]
    if state is not None:
        action["state"] = state
    if priority is not None:
        action["priority"] = priority
    if note is not None or clear_note:
        action["note"] = note
    if target_date is not None or clear_target_date:
        action["target_date"] = target_date
    return validate_board(result)


def board_report(
    board: dict[str, Any],
    *,
    state: str | None = None,
    priority: str | None = None,
    course_id: str | None = None,
    kind: str | None = None,
    limit: int = 50,
    include_notes: bool = True,
) -> dict[str, Any]:
    _require(state is None or state in STATES, "invalid_state")
    _require(priority is None or priority in PRIORITIES, "invalid_priority")
    _require(kind is None or kind in {"assignment", "personal"}, "invalid_kind")
    _require(
        course_id is None or (course_id.isascii() and course_id.isdecimal()),
        "invalid_course_id",
    )
    _require(1 <= limit <= 200, "invalid_limit")
    actions = board["actions"]
    selected = [
        a
        for a in actions
        if (state is None or a["state"] == state)
        and (priority is None or a["priority"] == priority)
        and (
            course_id is None
            or a["assignment"] is not None
            and a["assignment"]["course_id"] == course_id
        )
        and (kind is None or (a["assignment"] is None) == (kind == "personal"))
    ]
    shown = copy.deepcopy(selected[:limit])
    if not include_notes:
        for action in shown:
            action["note"] = None
    return {
        "kind": "student_study_board_report",
        "schema_version": 1,
        "offline": True,
        "board_id": board["board_id"],
        "revision": board["revision"],
        "created_at": board["created_at"],
        "revised_at": board["revised_at"],
        "source": board["source"],
        "counts": {
            "observed_actions": len(actions),
            "matching_actions": len(selected),
            "shown_actions": len(shown),
            "omitted_by_limit": len(selected) - len(shown),
            "by_state": {s: sum(a["state"] == s for a in actions) for s in STATES},
            "by_priority": {p: sum(a["priority"] == p for a in actions) for p in PRIORITIES},
        },
        "filters": {
            "state": state,
            "priority": priority,
            "course_id": course_id,
            "kind": kind,
            "limit": limit,
            "notes_included": include_notes,
        },
        "actions": shown,
        "provider_state_verified": False,
        "planning_state_manual": True,
    }


def reconcile(
    board: dict[str, Any],
    snapshot: dict[str, Any],
    *,
    limit: int = 100,
    require_newer: bool = True,
    include_status_counts: bool = False,
) -> dict[str, Any]:
    _require(1 <= limit <= 200, "invalid_limit")
    if require_newer:
        try:
            check_order({"generated_at": board["source"]["generated_at"]}, snapshot)
        except ReviewInputError as exc:
            raise BoardError(str(exc)) from None
    courses = {entry["course"]["id"]: entry for entry in snapshot["courses"]}
    assignment_index: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for cid, entry in courses.items():
        if entry["sources"]["assignments"]["status"] != "success":
            continue
        grouped: dict[str, list[dict[str, Any]]] = {}
        for record in entry["assignments"]:
            grouped.setdefault(record["id"], []).append(record)
        assignment_index[cid] = grouped
    observations = []
    status_counts: dict[str, int] = {}
    for action in board["actions"]:
        ref = action["assignment"]
        if ref is None:
            continue
        entry = courses.get(ref["course_id"])
        status = "course_not_included"
        changes: list[dict[str, str | None]] = []
        source_status = None
        completeness = None
        if entry is not None:
            source = entry["sources"]["assignments"]
            source_status = source["status"]
            completeness = _display(source.get("completeness"), 100)
            if source_status == "failed":
                status = "source_failed"
            elif source_status == "not_requested":
                status = "source_not_requested"
            else:
                matches = assignment_index[ref["course_id"]].get(ref["provider_id"], [])
                if len(matches) > 1 or ref["identity_ambiguous"]:
                    status = "identity_ambiguous"
                elif len(matches) == 1:
                    status = "still_observed"
                    record = matches[0]
                    for field, key in (
                        ("title", "name"),
                        ("due_date", "due_date"),
                        ("submission_status", "submission_status"),
                    ):
                        new = _display(record.get(key))
                        if ref[field] != new:
                            changes.append({"field": field, "saved": ref[field], "new": new})
                elif (
                    completeness == "below_page_size_boundary"
                    and ref["source_completeness"] == "below_page_size_boundary"
                ):
                    status = "not_observed"
                else:
                    status = "unknown_due_to_incomplete_source"
        status_counts[status] = status_counts.get(status, 0) + 1
        observations.append(
            {
                "action_id": action["id"],
                "course_id": ref["course_id"],
                "provider_id": ref["provider_id"],
                "manual_state": action["state"],
                "status": status,
                "source_status": source_status,
                "source_completeness": completeness,
                "changes": changes,
            }
        )
    result = {
        "kind": "student_study_reconciliation",
        "schema_version": 1,
        "offline": True,
        "board_id": board["board_id"],
        "board_revision": board["revision"],
        "board_source_generated_at": board["source"]["generated_at"],
        "new_snapshot_generated_at": snapshot["generated_at"],
        "same_origin_verified": False,
        "planning_state_changed": False,
        "observed_references": len(observations),
        "shown_references": min(len(observations), limit),
        "omitted_by_limit": max(0, len(observations) - limit),
        "observations": observations[:limit],
    }
    if include_status_counts:
        result["status_counts"] = status_counts
    return result


def render_report(payload: dict[str, Any], *, markdown: bool = False) -> str:
    esc = inert_markdown_text if markdown else lambda value: terminal_field(omit_urls(value))
    if payload["kind"] == "student_study_board_report":
        c = payload["counts"]
        lines = [
            "# Personal study board" if markdown else "Personal study board",
            "",
            f"Board: {payload['board_id']} revision {payload['revision']}",
            f"Created: {payload['created_at']}",
            f"Source snapshot captured: {payload['source']['generated_at']}; "
            f"partial: {str(payload['source']['partial']).lower()}",
            "Planning states and priorities are manual; Brightspace state is unverified.",
            "Saved assignment coverage and provider totals are unverified.",
            f"Actions: {c['observed_actions']} observed, {c['matching_actions']} matching, "
            f"{c['shown_actions']} shown, {c['omitted_by_limit']} omitted",
            "States: " + ", ".join(f"{s} {n}" for s, n in c["by_state"].items()),
            "Priorities: " + ", ".join(f"{s} {n}" for s, n in c["by_priority"].items()),
        ]
        for read in payload["source"]["assignment_reads"]:
            lines.append(
                f"Course {read['course_id']} assignment read: {read['status']}; "
                f"coverage: {esc(read['completeness']) if read['completeness'] else 'unknown'}"
            )
        groups: dict[str | None, list[dict[str, Any]]] = {}
        for action in payload["actions"]:
            ref = action["assignment"]
            groups.setdefault(ref["course_id"] if ref else None, []).append(action)
        for cid in sorted(key for key in groups if key is not None) + (
            [None] if None in groups else []
        ):
            actions = groups[cid]
            ref = actions[0]["assignment"]
            heading = f"{esc(ref['course_code'])} ({cid})" if ref else "Personal actions"
            lines.extend(("", f"## {heading}" if markdown else heading))
            for action in actions:
                ref = action["assignment"]
                lines.append(
                    f"- [{action['id']}] {esc(action['title'])} | "
                    f"{action['state']} | {action['priority']}"
                )
                if action["target_date"]:
                    lines.append(f"  Personal target: {action['target_date']}")
                if action["note"]:
                    lines.append(f"  Note: {esc(action['note'])}")
                if ref:
                    due = esc(ref["due_date"]) if ref["due_date"] else "unknown"
                    submission = (
                        esc(ref["submission_status"]) if ref["submission_status"] else "unknown"
                    )
                    lines.append(
                        f"  Provider assignment {esc(ref['provider_id'])}; displayed due: {due}; "
                        f"displayed submission status: {submission}"
                    )
        if "assignments" not in payload["source"]["requested_sources"] or any(
            r["status"] != "success" for r in payload["source"]["assignment_reads"]
        ):
            lines.append(
                "Some assignment reads failed or were not requested; "
                "imported actions are incomplete."
            )
        return "\n".join(lines) + "\n"
    lines = [
        "# Study board snapshot review" if markdown else "Study board snapshot review",
        "",
        "Read-only comparison; personal planning states were not changed.",
        "Snapshot origin continuity is unverified.",
        f"Board source captured: {payload['board_source_generated_at']}",
        f"New snapshot captured: {payload['new_snapshot_generated_at']}",
        f"References: {payload['observed_references']} observed, "
        f"{payload['shown_references']} shown, {payload['omitted_by_limit']} omitted",
    ]
    for item in payload["observations"]:
        lines.append(
            f"- [{item['action_id']}] course {item['course_id']} "
            f"assignment {esc(item['provider_id'])}: {item['status']} "
            f"(manual: {item['manual_state']})"
        )
        for change in item["changes"]:
            lines.append(
                f"  {change['field']}: "
                f"{esc(change['saved']) if change['saved'] else 'unknown'} -> "
                f"{esc(change['new']) if change['new'] else 'unknown'}"
            )
    return "\n".join(lines) + "\n"
