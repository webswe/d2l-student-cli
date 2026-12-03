"""Pure, offline operations over explicitly supplied study-board revisions."""

from __future__ import annotations

import copy
import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.study_board import (
    MAX_NOTE,
    MAX_TASKS,
    MAX_TITLE,
    PRIORITIES,
    STATES,
    BoardError,
    _require,
    _short,
    _target,
    _uuid,
    load_board,
    load_local_json_bytes,
    parse_local_json,
    revise,
    validate_board,
)

MAX_HISTORY = 20
MAX_HISTORY_BYTES = 40 * 1024 * 1024
MAX_CHANGES_BYTES = 64 * 1024
MAX_OPERATIONS = 100
MAX_RESULTS = 200
_MANUAL = ("title", "state", "priority", "target_date", "note")


def _same_board(older: dict[str, Any], newer: dict[str, Any]) -> None:
    _require(older["board_id"] == newer["board_id"], "different_board")
    _require(older["created_at"] == newer["created_at"], "inconsistent_creation")
    _require(older["source"] == newer["source"], "inconsistent_source")


def _chronology(older: dict[str, Any], newer: dict[str, Any]) -> None:
    _require(
        datetime.fromisoformat(older["revised_at"]) <= datetime.fromisoformat(newer["revised_at"]),
        "inconsistent_chronology",
    )


def _counts(board: dict[str, Any]) -> dict[str, Any]:
    actions = board["actions"]
    return {
        "actions": len(actions),
        "by_state": {s: sum(a["state"] == s for a in actions) for s in STATES},
        "by_priority": {p: sum(a["priority"] == p for a in actions) for p in PRIORITIES},
    }


def history(paths: list[Path], *, summary: bool = False) -> dict[str, Any]:
    _require(1 <= len(paths) <= MAX_HISTORY, "invalid_history_count")
    _require(len({str(p.absolute()) for p in paths}) == len(paths), "duplicate_input")
    loaded = []
    total_bytes = 0
    for path in paths:
        board, digest = load_board(path)
        try:
            size = os.lstat(path).st_size
        except OSError:
            raise BoardError("file_unreadable") from None
        total_bytes += size
        _require(total_bytes <= MAX_HISTORY_BYTES, "history_too_large")
        loaded.append((board, digest, size))
    loaded.sort(key=lambda item: item[0]["revision"])
    first = loaded[0][0]
    seen: set[int] = set()
    for board, _, _ in loaded:
        _same_board(first, board)
        _require(
            datetime.fromisoformat(board["created_at"])
            <= datetime.fromisoformat(board["revised_at"]),
            "inconsistent_chronology",
        )
        _require(board["revision"] not in seen, "duplicate_revision")
        seen.add(board["revision"])
    entries = []
    gaps = []
    mismatches = 0
    for index, (board, digest, _) in enumerate(loaded):
        link = "root" if board["revision"] == 1 else "previous_not_supplied"
        if index:
            prior, prior_digest, _ = loaded[index - 1]
            _chronology(prior, board)
            gap = board["revision"] - prior["revision"] - 1
            if gap:
                link = "missing_intermediate"
                gaps.append(
                    {
                        "after_revision": prior["revision"],
                        "before_revision": board["revision"],
                        "count": gap,
                    }
                )
            else:
                link = (
                    "verified_adjacent"
                    if board["parent_sha256"] == prior_digest
                    else "parent_hash_mismatch"
                )
                mismatches += link == "parent_hash_mismatch"
        entries.append(
            {
                "revision": board["revision"],
                "revised_at": board["revised_at"],
                "parent_sha256": board["parent_sha256"],
                "sha256": digest,
                "link": link,
                "counts": _counts(board),
            }
        )
    status = (
        "inconsistent"
        if mismatches
        else "incomplete"
        if gaps or first["revision"] != 1
        else "verified_supplied_chain"
    )
    return {
        "kind": "student_study_history",
        "schema_version": 1,
        "offline": True,
        "board_id": first["board_id"],
        "created_at": first["created_at"],
        "supplied_revisions": len(loaded),
        "first_revision": first["revision"],
        "latest_revision": loaded[-1][0]["revision"],
        "status": status,
        "missing_links": gaps,
        "mismatched_links": mismatches,
        "entries": entries
        if not summary
        else [entries[0], entries[-1]]
        if len(entries) > 1
        else entries,
        "omitted_entries": 0 if not summary else max(0, len(entries) - 2),
        "hashes_authenticate_author": False,
    }


def _relationship(older: dict[str, Any], old_hash: str, newer: dict[str, Any]) -> str:
    _same_board(older, newer)
    _require(older["revision"] < newer["revision"], "revision_order")
    _chronology(older, newer)
    if newer["revision"] != older["revision"] + 1:
        return "nonadjacent_unverified"
    return "verified_adjacent" if newer["parent_sha256"] == old_hash else "parent_hash_mismatch"


def compare(
    older: dict[str, Any], old_hash: str, newer: dict[str, Any], *, limit: int = 100
) -> dict[str, Any]:
    _require(1 <= limit <= MAX_RESULTS, "invalid_limit")
    relationship = _relationship(older, old_hash, newer)
    old_actions = {a["id"]: a for a in older["actions"]}
    new_actions = {a["id"]: a for a in newer["actions"]}
    changes = []
    for action_id in sorted(old_actions.keys() | new_actions.keys()):
        old = old_actions.get(action_id)
        new = new_actions.get(action_id)
        if old is None or new is None:
            selected = new if new is not None else old
            assert selected is not None
            changes.append(
                {
                    "action_id": action_id,
                    "change": "added" if old is None else "absent",
                    "title": selected["title"],
                    "fields": [],
                    "values": {},
                    "note_changed": False,
                    "observed_reference_fields": [],
                }
            )
            continue
        fields = [field for field in _MANUAL if field != "note" and old[field] != new[field]]
        old_ref, new_ref = old["assignment"], new["assignment"]
        if old_ref is None or new_ref is None:
            observed_fields = ["assignment"] if old_ref != new_ref else []
        else:
            observed_fields = [key for key in sorted(old_ref) if old_ref[key] != new_ref[key]]
        note_changed = old["note"] != new["note"]
        if fields or note_changed or observed_fields:
            changes.append(
                {
                    "action_id": action_id,
                    "change": "changed",
                    "title": new["title"],
                    "fields": fields,
                    "values": {field: {"old": old[field], "new": new[field]} for field in fields},
                    "note_changed": note_changed,
                    "observed_reference_fields": observed_fields,
                }
            )
    return {
        "kind": "student_study_comparison",
        "schema_version": 1,
        "offline": True,
        "board_id": older["board_id"],
        "old_revision": older["revision"],
        "new_revision": newer["revision"],
        "relationship": relationship,
        "endpoint_differences_only": relationship != "verified_adjacent",
        "observed_changes": len(changes),
        "shown_changes": min(len(changes), limit),
        "omitted_by_limit": max(0, len(changes) - limit),
        "changes": changes[:limit],
        "notes_disclosed": False,
        "provider_state_verified": False,
    }


def load_changes(path: Path) -> dict[str, Any]:
    value = parse_local_json(load_local_json_bytes(path, MAX_CHANGES_BYTES, "changes_too_large"))
    _require(
        isinstance(value, dict) and set(value) == {"kind", "schema_version", "operations"},
        "invalid_changes",
    )
    _require(value["kind"] == "student_study_batch_changes", "invalid_changes")
    _require(
        type(value["schema_version"]) is int and value["schema_version"] == 1, "unsupported_schema"
    )
    ops = value["operations"]
    _require(isinstance(ops, list) and 1 <= len(ops) <= MAX_OPERATIONS, "invalid_operation_count")
    seen: set[str] = set()
    for op in ops:
        _require(
            isinstance(op, dict)
            and isinstance(op.get("op_id"), str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", op["op_id"]) is not None,
            "invalid_operation",
        )
        _require(op["op_id"] not in seen, "duplicate_operation")
        seen.add(op["op_id"])
        kind = op.get("op")
        if kind == "add":
            _require(
                set(op) == {"op_id", "op", "title", "priority", "note", "target_date"},
                "invalid_operation",
            )
            _require(_short(op["title"], MAX_TITLE), "invalid_title")
            _require(op["priority"] in PRIORITIES, "invalid_priority")
            _require(op["note"] is None or _short(op["note"], MAX_NOTE), "invalid_note")
            _require(_target(op["target_date"]), "invalid_target_date")
        elif kind == "set":
            _require(set(op) == {"op_id", "op", "task_id", "field", "value"}, "invalid_operation")
            _require(_uuid(op["task_id"]), "invalid_task_id")
            field, field_value = op["field"], op["value"]
            _require(field in _MANUAL, "invalid_field")
            if field == "title":
                _require(_short(field_value, MAX_TITLE), "invalid_title")
            elif field == "state":
                _require(field_value in STATES, "invalid_state")
            elif field == "priority":
                _require(field_value in PRIORITIES, "invalid_priority")
            elif field == "note":
                _require(field_value is None or _short(field_value, MAX_NOTE), "invalid_note")
            else:
                _require(_target(field_value), "invalid_target_date")
        else:
            raise BoardError("unsupported_operation")
    return cast(dict[str, Any], value)


def batch(
    board: dict[str, Any], parent_hash: str, changes: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    result = revise(board, parent_hash)
    existing = {a["id"]: a for a in result["actions"]}
    created = []
    for op in changes["operations"]:
        if op["op"] == "add":
            _require(len(result["actions"]) < MAX_TASKS, "too_many_tasks")
            action_id = str(uuid4())
            result["actions"].append(
                {
                    "id": action_id,
                    "title": op["title"],
                    "state": "todo",
                    "priority": op["priority"],
                    "note": op["note"],
                    "target_date": op["target_date"],
                    "assignment": None,
                }
            )
            created.append({"op_id": op["op_id"], "action_id": action_id})
        else:
            action = existing.get(op["task_id"])
            _require(action is not None, "unknown_task")
            assert action is not None
            _require(
                op["field"] != "title" or action["assignment"] is None, "cannot_rename_assignment"
            )
            action[op["field"]] = op["value"]
    return validate_board(result), created


def find(
    board: dict[str, Any],
    query: str,
    *,
    state: str | None = None,
    priority: str | None = None,
    course_id: str | None = None,
    kind: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    _require(_short(query, 100), "invalid_query")
    _require(state is None or state in STATES, "invalid_state")
    _require(priority is None or priority in PRIORITIES, "invalid_priority")
    _require(kind is None or kind in {"personal", "assignment"}, "invalid_kind")
    _require(
        course_id is None or (course_id.isascii() and course_id.isdecimal()), "invalid_course_id"
    )
    _require(1 <= limit <= MAX_RESULTS, "invalid_limit")
    folded = unicodedata.normalize("NFKC", query).casefold()
    matches = []
    for action in board["actions"]:
        ref = action["assignment"]
        if (
            state is not None
            and action["state"] != state
            or priority is not None
            and action["priority"] != priority
        ):
            continue
        if course_id is not None and (ref is None or ref["course_id"] != course_id):
            continue
        if kind is not None and (ref is None) != (kind == "personal"):
            continue
        targets = [
            action["id"],
            action["title"],
            action["state"],
            action["priority"],
            action["target_date"] or "",
        ]
        if ref:
            targets.extend((ref["course_code"], ref["course_id"], ref["provider_id"]))
        if any(folded in unicodedata.normalize("NFKC", target).casefold() for target in targets):
            matches.append(
                {
                    "action_id": action["id"],
                    "title": action["title"],
                    "state": action["state"],
                    "priority": action["priority"],
                    "kind": "assignment" if ref else "personal",
                    "course_id": ref["course_id"] if ref else None,
                    "course_code": ref["course_code"] if ref else None,
                    "target_date": action["target_date"],
                }
            )
    matches.sort(key=lambda item: item["action_id"])
    return {
        "kind": "student_study_search",
        "schema_version": 1,
        "offline": True,
        "board_id": board["board_id"],
        "revision": board["revision"],
        "matching_actions": len(matches),
        "shown_actions": min(len(matches), limit),
        "omitted_by_limit": max(0, len(matches) - limit),
        "actions": matches[:limit],
        "notes_searched": False,
        "notes_disclosed": False,
    }


def restore(
    current: dict[str, Any], current_hash: str, earlier: dict[str, Any], earlier_hash: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    relationship = _relationship(earlier, earlier_hash, current)
    _require(relationship != "parent_hash_mismatch", "parent_hash_mismatch")
    result = revise(current, current_hash)
    old_actions = {a["id"]: a for a in earlier["actions"]}
    current_actions = {a["id"]: a for a in result["actions"]}
    restored = 0
    for action_id, action in current_actions.items():
        old = old_actions.get(action_id)
        if old:
            for field in _MANUAL:
                action[field] = copy.deepcopy(old[field])
            restored += 1
    revived = [copy.deepcopy(a) for a in earlier["actions"] if a["id"] not in current_actions]
    result["actions"].extend(revived)
    validate_board(result)
    report = {
        "kind": "student_study_restore_report",
        "schema_version": 1,
        "offline": True,
        "board_id": current["board_id"],
        "current_revision": current["revision"],
        "source_revision": earlier["revision"],
        "new_revision": result["revision"],
        "source_relationship": relationship,
        "direct_parent_sha256": current_hash,
        "restored_actions": restored,
        "revived_actions": len(revived),
        "later_actions_retained": len(current_actions) - restored,
        "provider_observations_from_current": not any(a["assignment"] for a in revived),
        "restoration_source_recorded_in_board": False,
    }
    return result, report


def render(payload: dict[str, Any], *, markdown: bool = False) -> str:
    esc = inert_markdown_text if markdown else lambda value: terminal_field(omit_urls(value))
    kind = payload["kind"]
    title = {
        "student_study_history": "Study board revision history",
        "student_study_comparison": "Personal board comparison",
        "student_study_search": "Find personal actions",
        "student_study_restore_report": "Restored personal plan",
    }[kind]
    lines = [f"# {title}" if markdown else title, "", f"Board: {payload['board_id']}"]
    if kind == "student_study_history":
        lines.append(
            f"Supplied revisions: {payload['supplied_revisions']}; status: {payload['status']}"
        )
        lines.append("SHA-256 links verify supplied adjacent bytes, not who authored them.")
        for item in payload["entries"]:
            count = item["counts"]["actions"]
            states = ", ".join(f"{s} {n}" for s, n in item["counts"]["by_state"].items())
            priorities = ", ".join(f"{p} {n}" for p, n in item["counts"]["by_priority"].items())
            lines.append(
                f"- Revision {item['revision']}: {item['link']}; {count} actions; "
                f"revised {item['revised_at']}"
            )
            lines.append(f"  States: {states}; priorities: {priorities}")
            if item["parent_sha256"]:
                lines.append(f"  Previous file SHA-256: {item['parent_sha256']}")
        if payload["omitted_entries"]:
            omitted = payload["omitted_entries"]
            lines.append(f"{omitted} intermediate entries omitted by summary.")
    elif kind == "student_study_comparison":
        relationship = payload["relationship"]
        lines.append(
            f"Revision {payload['old_revision']} to {payload['new_revision']}: {relationship}"
        )
        lines.append("Personal differences only; provider completion is unverified.")
        lines.append("Note values are hidden.")
        observed = payload["observed_changes"]
        shown = payload["shown_changes"]
        omitted = payload["omitted_by_limit"]
        lines.append(f"Changes: {observed} observed, {shown} shown, {omitted} omitted")
        for item in payload["changes"]:
            fields = ", ".join(item["fields"]) or "none"
            note_changed = str(item["note_changed"]).lower()
            lines.append(
                f"- [{item['action_id']}] {esc(item['title'])}: {item['change']}; "
                f"fields: {fields}; note changed: {note_changed}"
            )
            if item["observed_reference_fields"]:
                observed = ", ".join(item["observed_reference_fields"])
                lines.append(f"  Saved assignment observation fields changed: {observed}")
            for field, values in item["values"].items():
                old_value = esc(values["old"]) if values["old"] is not None else "none"
                new_value = esc(values["new"]) if values["new"] is not None else "none"
                lines.append(f"  {field}: {old_value} -> {new_value}")
    elif kind == "student_study_search":
        matching = payload["matching_actions"]
        shown = payload["shown_actions"]
        omitted = payload["omitted_by_limit"]
        lines.append(
            f"Revision {payload['revision']}; {matching} matching, {shown} shown, {omitted} omitted"
        )
        for item in payload["actions"]:
            course = (
                f"; {esc(item['course_code'])} ({item['course_id']})" if item["course_code"] else ""
            )
            lines.append(
                f"- [{item['action_id']}] {esc(item['title'])} | {item['state']} | "
                f"{item['priority']} | {item['kind']}{course}"
            )
    else:
        lines.append(
            f"Revision {payload['new_revision']} derives from current "
            f"revision {payload['current_revision']}."
        )
        lines.append(
            f"Restored {payload['restored_actions']}, revived {payload['revived_actions']}, "
            f"retained later {payload['later_actions_retained']} actions."
        )
        source_revision = payload["source_revision"]
        source_relationship = payload["source_relationship"]
        lines.append(f"Earlier source revision: {source_revision}; {source_relationship}.")
        lines.append("Brightspace observations remain from the current board.")
        if not payload["provider_observations_from_current"]:
            lines.append("Revived assignment references retain earlier saved observations.")
        lines.append("No provider state changed.")
    return "\n".join(lines) + "\n"


def json_report(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":")) + "\n"
