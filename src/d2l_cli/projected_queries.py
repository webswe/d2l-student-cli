"""Deterministic, bounded queries over validated projected academic evidence."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.markdown_report import omit_urls
from d2l_cli.projected_evidence import EvidenceError, _id, _timestamp
from d2l_cli.snapshot_compare import SOURCES
from d2l_cli.student_entities import MAX_OFFSET, MAX_PAGE
from d2l_cli.student_situation import _displayed_date
from d2l_cli.text_search import normalize_search_text, validate_search_text

MAX_ITEMS = 100
_SENSITIVE = frozenset({"score", "displayed_grade", "displayed_points"})


def _safe(value: str) -> str:
    clean = omit_urls(sanitize_plain_text(value, preserve_lines=False))
    return clean[:200]


def _field(field: dict[str, Any], *, name: str, show_grades: bool) -> dict[str, Any]:
    state = field["state"]
    value = field["value"]
    hidden = name in _SENSITIVE and state == "observed_value" and not show_grades
    return {
        "state": state,
        "value": _safe(value) if state == "observed_value" and not hidden else None,
        "grade_value_hidden": hidden,
    }


def _course(entry: dict[str, Any]) -> dict[str, Any]:
    raw = entry["course"]
    return {
        "id": raw["id"],
        "code": _field(raw["code"], name="code", show_grades=False),
        "name": _field(raw["name"], name="name", show_grades=False),
    }


def _assignment(row: dict[str, Any], *, ambiguous: bool, show_grades: bool) -> dict[str, Any]:
    due = row["due_date"]
    state = due["state"]
    date_status, calendar = (
        _displayed_date(due["value"])
        if state == "observed_value"
        else ("observed_null", None)
        if state == "observed_null"
        else (state, None)
    )
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "identity_ambiguous": ambiguous,
        "title": _field(row["title"], name="title", show_grades=show_grades),
        "due_date": _field(due, name="due_date", show_grades=show_grades),
        "displayed_calendar_date": calendar,
        "due_date_status": date_status,
        "submission_status": _field(
            row["submission_status"], name="submission_status", show_grades=show_grades
        ),
        "score": _field(row["score"], name="score", show_grades=show_grades),
        "academic_completion_verified": False,
    }


def _grade(row: dict[str, Any], *, ambiguous: bool, show_grades: bool) -> dict[str, Any]:
    return {
        "course_id": row["course_id"],
        "identity_ambiguous": ambiguous,
        **{
            name: _field(row[name], name=name, show_grades=show_grades)
            for name in ("label", "displayed_grade", "displayed_points")
        },
    }


def _announcement(row: dict[str, Any], *, ambiguous: bool) -> dict[str, Any]:
    return {
        "id": row["id"],
        "course_id": row["course_id"],
        "identity_ambiguous": ambiguous,
        "title": _field(row["title"], name="title", show_grades=False),
    }


def _selected(doc: dict[str, Any], ids: tuple[str, ...]) -> list[dict[str, Any]]:
    if len(ids) > 20 or len(ids) != len(set(ids)) or any(not _id(cid) for cid in ids):
        raise EvidenceError("invalid_course_selection")
    requested = set(doc["acquisition"]["requested_course_ids"])
    if set(ids) - requested:
        raise EvidenceError("course_not_requested")
    selected = [e for e in doc["courses"] if not ids or e["course"]["id"] in ids]
    return sorted(
        selected,
        key=lambda e: ((e["course"]["code"]["value"] or "").casefold(), e["course"]["id"]),
    )


def _meta(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "evidence_profile": doc["evidence_profile"],
        "acquisition": doc["acquisition"],
        "origin_verified": False,
        "provider_totals_verified": False,
        "academic_completion_verified": False,
        "offline": True,
    }


def _sources(selected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"course_id": e["course"]["id"], "sources": e["sources"]} for e in selected]


def _scope(
    doc: dict[str, Any],
    selected: list[dict[str, Any]],
    ids: tuple[str, ...],
    sources: tuple[str, ...],
) -> dict[str, Any]:
    acquisition = doc["acquisition"]
    requested = set(acquisition["requested_course_ids"])
    observed = set(acquisition["observed_course_ids"])
    query = set(ids) if ids else requested
    missing = sorted(requested - observed)
    query_missing = sorted(query - observed)

    def incomplete(entries: list[dict[str, Any]], relevant: tuple[str, ...]) -> bool:
        return any(
            entry["sources"][source]["status"] != "success"
            or entry["sources"][source]["completeness"] != "complete"
            for entry in entries
            for source in relevant
        )

    return {
        "requested_course_ids": sorted(requested),
        "observed_course_ids": sorted(observed),
        "missing_requested_course_ids": missing,
        "selected_course_ids": sorted(query),
        "selected_observed_course_ids": sorted(query & observed),
        "selected_missing_course_ids": query_missing,
        "selected_sources": list(sources),
        "acquisition_sources": _sources(doc["courses"]),
        "query_source_incomplete": incomplete(selected, sources),
        "acquisition_incomplete": bool(missing)
        or incomplete(doc["courses"], tuple(acquisition["requested_sources"])),
        "provider_wide_absence_verified": False,
    }


def situation(
    doc: dict[str, Any],
    *,
    course_ids: tuple[str, ...] = (),
    due_from: str | None = None,
    due_to: str | None = None,
    due_kind: str = "any",
    limit: int = 20,
    show_grades: bool = False,
) -> dict[str, Any]:
    """Compose a bounded preview while retaining source and availability evidence."""
    if type(limit) is not int or not 1 <= limit <= MAX_ITEMS:
        raise EvidenceError("invalid_limit")
    if due_kind not in {"any", "recognized", "unrecognized"}:
        raise EvidenceError("invalid_due_kind")
    try:
        start = date.fromisoformat(due_from) if due_from is not None else None
        end = date.fromisoformat(due_to) if due_to is not None else None
    except ValueError:
        raise EvidenceError("invalid_date_range") from None
    if (
        (start is not None and start.isoformat() != due_from)
        or (end is not None and end.isoformat() != due_to)
        or (start is not None and end is not None and start > end)
        or (due_kind == "unrecognized" and (start is not None or end is not None))
    ):
        raise EvidenceError("invalid_date_range")
    selected = _selected(doc, course_ids)
    candidates: dict[str, list[tuple[tuple[Any, ...], dict[str, Any], dict[str, Any], bool]]] = {
        source: [] for source in SOURCES
    }
    date_counts = {
        name: 0
        for name in (
            "recognized_naive",
            "missing",
            "unrecognized",
            "observed_null",
            "unavailable",
            "unknown",
        )
    }
    for entry in selected:
        cid = entry["course"]["id"]
        for source in SOURCES:
            if entry["sources"][source]["status"] != "success":
                continue
            rows = entry[source]
            if source == "assignments":
                duplicates = Counter(row["id"] for row in rows)
            elif source == "grades":
                duplicates = Counter(
                    row["label"]["value"]
                    for row in rows
                    if row["label"]["state"] == "observed_value"
                )
            else:
                duplicates = Counter(row["id"] for row in rows)
            for index, row in enumerate(rows):
                if source == "assignments":
                    due = row["due_date"]
                    status, calendar = (
                        _displayed_date(due["value"])
                        if due["state"] == "observed_value"
                        else (due["state"], None)
                    )
                    date_counts[status] += 1
                    if due_kind == "recognized" and calendar is None:
                        continue
                    if due_kind == "unrecognized" and calendar is not None:
                        continue
                    if start is not None and (calendar is None or calendar < start.isoformat()):
                        continue
                    if end is not None and (calendar is None or calendar > end.isoformat()):
                        continue
                    sort_key: tuple[Any, ...] = (
                        calendar is None,
                        calendar or "",
                        cid,
                        row["id"],
                        index,
                    )
                    ambiguous = duplicates[row["id"]] != 1
                elif source == "grades":
                    label = row["label"]["value"]
                    ambiguous = label is None or duplicates[label] != 1
                    sort_key = (cid, label or "", index)
                else:
                    ambiguous = duplicates[row["id"]] != 1
                    sort_key = (cid, row["id"], index)
                candidates[source].append((sort_key, entry, row, ambiguous))
    sections: dict[str, Any] = {}
    for source in SOURCES:
        ordered = sorted(candidates[source], key=lambda item: item[0])
        sections[source] = {
            "matching_count": len(ordered),
            "shown_count": min(limit, len(ordered)),
            "omitted_by_limit": max(0, len(ordered) - limit),
            "items": [
                {
                    "course": _course(entry),
                    "record": _assignment(row, ambiguous=ambiguous, show_grades=show_grades)
                    if source == "assignments"
                    else _grade(row, ambiguous=ambiguous, show_grades=show_grades)
                    if source == "grades"
                    else _announcement(row, ambiguous=ambiguous),
                }
                for _, entry, row, ambiguous in ordered[:limit]
            ],
        }
    scope = _scope(doc, selected, course_ids, tuple(SOURCES))
    return {
        "kind": "projected_academic_situation",
        "schema_version": 1,
        **_meta(doc),
        "selection": {
            "course_ids": list(course_ids),
            "due_from": due_from,
            "due_to": due_to,
            "due_kind": due_kind,
            "limit": limit,
            "grade_values_requested": show_grades,
        },
        "sources": _sources(selected),
        "scope": scope,
        "due_date_counts": date_counts,
        "records": sections,
        "incomplete_evidence": bool(scope["selected_missing_course_ids"])
        or scope["query_source_incomplete"]
        or not scope["selected_course_ids"],
        "date_note": "Displayed calendar dates do not establish overdue or submission status.",
    }


def search(
    doc: dict[str, Any],
    *,
    query: str,
    kind: str = "all",
    strategy: str = "contains",
    course_id: str | None = None,
    limit: int = 20,
    offset: int = 0,
    show_grades: bool = False,
) -> dict[str, Any]:
    """Match every saved course and assignment before bounded pagination."""
    if kind not in {"all", "course", "assignment"} or strategy not in {"exact", "contains"}:
        raise EvidenceError("invalid_search_options")
    if (
        type(limit) is not int
        or type(offset) is not int
        or not 1 <= limit <= MAX_PAGE
        or not 0 <= offset <= MAX_OFFSET
    ):
        raise EvidenceError("invalid_pagination")
    if course_id is not None and not _id(course_id):
        raise EvidenceError("invalid_course_id")
    try:
        folded = validate_search_text(query)
    except ValueError:
        raise EvidenceError("invalid_search_text") from None
    selected = _selected(doc, (course_id,) if course_id is not None else ())

    def matches(field: dict[str, Any]) -> bool:
        if field["state"] != "observed_value":
            return False
        value = normalize_search_text(field["value"])
        return value == folded if strategy == "exact" else folded in value

    hits: list[tuple[tuple[Any, ...], dict[str, Any], dict[str, Any] | None, list[str], bool]] = []
    source_evidence = []
    unavailable_fields = Counter[str]()
    field_states: dict[str, Counter[str]] = {
        name: Counter[str]() for name in ("code", "name", "title")
    }
    for entry in selected:
        ref = entry["course"]
        cid = ref["id"]
        code = ref["code"]["value"] or ""
        if kind in {"all", "course"}:
            for name in ("code", "name"):
                field_states[name][ref[name]["state"]] += 1
                if ref[name]["state"] != "observed_value":
                    unavailable_fields[name] += 1
            fields = [
                name
                for name in ("id", "code", "name")
                if (cid == query if name == "id" else matches(ref[name]))
            ]
            if fields:
                hits.append((("course", code.casefold(), cid, "", 0), entry, None, fields, False))
        if kind in {"all", "assignment"}:
            state = entry["sources"]["assignments"]
            rows = entry["assignments"] if state["status"] == "success" else []
            duplicates = Counter(row["id"] for row in rows)
            matched = 0
            for index, row in enumerate(rows):
                field_states["title"][row["title"]["state"]] += 1
                if row["title"]["state"] != "observed_value":
                    unavailable_fields["title"] += 1
                fields = [
                    name
                    for name in ("id", "title")
                    if (row["id"] == query if name == "id" else matches(row["title"]))
                ]
                if fields:
                    matched += 1
                    hits.append(
                        (
                            ("assignment", code.casefold(), cid, row["id"], index),
                            entry,
                            row,
                            fields,
                            duplicates[row["id"]] != 1,
                        )
                    )
            source_evidence.append(
                {
                    "course_id": cid,
                    "assignments": state,
                    "matching_count": matched if state["status"] == "success" else None,
                }
            )
    hits.sort(key=lambda item: item[0])
    page = [
        {
            "kind": "course" if row is None else "assignment",
            "course": _course(entry),
            **(
                {}
                if row is None
                else {"assignment": _assignment(row, ambiguous=ambiguous, show_grades=show_grades)}
            ),
            "matched_fields": fields,
        }
        for _, entry, row, fields, ambiguous in hits[offset : offset + limit]
    ]
    total = len(hits)
    scope = _scope(
        doc,
        selected,
        (course_id,) if course_id is not None else (),
        ("assignments",) if kind != "course" else (),
    )
    return {
        "kind": "projected_academic_search",
        "schema_version": 1,
        **_meta(doc),
        "selection": {
            "query": _safe(query),
            "kind": kind,
            "strategy": strategy,
            "course_id": course_id,
            "limit": limit,
            "offset": offset,
            "grade_values_requested": show_grades,
        },
        "source_evidence": source_evidence,
        "scope": scope,
        "searchable_field_not_observed_counts": dict(sorted(unavailable_fields.items())),
        "searchable_field_availability_counts": {
            name: dict(sorted(states.items())) for name, states in field_states.items() if states
        },
        "matching_count": total,
        "returned_count": len(page),
        "omitted_before": min(offset, total),
        "omitted_after": max(0, total - offset - len(page)),
        "has_more": offset + len(page) < total,
        "end_of_results": offset + len(page) >= total,
        "items": page,
        "unknown_evidence": bool(scope["selected_missing_course_ids"])
        or scope["query_source_incomplete"]
        or bool(unavailable_fields)
        or not scope["selected_course_ids"],
    }


def lookup(
    doc: dict[str, Any],
    *,
    course_id: str,
    assignment_id: str,
    show_grades: bool = False,
) -> dict[str, Any]:
    """Return only a unique observed course-scoped assignment."""
    if not _id(course_id) or not _id(assignment_id):
        raise EvidenceError("invalid_entity_id")
    entry = next((e for e in doc["courses"] if e["course"]["id"] == course_id), None)
    source = entry["sources"]["assignments"] if entry is not None else None
    matches = (
        [row for row in entry["assignments"] if row["id"] == assignment_id]
        if entry is not None and source is not None and source["status"] == "success"
        else []
    )
    if entry is None or source is None:
        status = (
            "requested_course_not_observed"
            if course_id in doc["acquisition"]["requested_course_ids"]
            else "unknown_course"
        )
    elif source["status"] == "failed":
        status = "failed_source"
    elif source["status"] == "not_requested":
        status = "unrequested_source"
    elif len(matches) > 1:
        status = "ambiguous_identity"
    elif matches:
        status = "unique_observed_match"
    elif not entry["assignments"]:
        status = "successfully_empty_source"
    else:
        status = "no_matching_record"
    return {
        "kind": "projected_academic_lookup",
        "schema_version": 1,
        **_meta(doc),
        "scope": {
            "requested_course_ids": sorted(doc["acquisition"]["requested_course_ids"]),
            "observed_course_ids": sorted(doc["acquisition"]["observed_course_ids"]),
            "missing_requested_course_ids": sorted(
                set(doc["acquisition"]["requested_course_ids"])
                - set(doc["acquisition"]["observed_course_ids"])
            ),
            "selected_course_id_requested": course_id in doc["acquisition"]["requested_course_ids"],
            "selected_course_id_observed": entry is not None,
            "provider_wide_absence_verified": False,
        },
        "selection": {
            "course_id": course_id,
            "assignment_id": assignment_id,
            "grade_values_requested": show_grades,
        },
        "status": status,
        "course": _course(entry) if entry is not None else None,
        "assignment_source": source,
        "matching_count": len(matches)
        if source is not None and source["status"] == "success"
        else None,
        "record": _assignment(matches[0], ambiguous=False, show_grades=show_grades)
        if len(matches) == 1
        else None,
    }


def compare(
    previous: dict[str, Any],
    current: dict[str, Any],
    *,
    limit: int = 100,
) -> dict[str, Any]:
    """Compare observed assignment fields without claiming provider origin."""
    if type(limit) is not int or not 1 <= limit <= 200:
        raise EvidenceError("invalid_limit")
    old_scope, new_scope = previous["acquisition"], current["acquisition"]
    reasons = []
    if previous["evidence_profile"] != current["evidence_profile"]:
        reasons.append("profile_mismatch")
    for key in ("requested_course_ids", "observed_course_ids", "requested_sources"):
        if set(old_scope[key]) != set(new_scope[key]):
            reasons.append(key + "_mismatch")
    if _timestamp(old_scope["completed_at"]) >= _timestamp(new_scope["started_at"]):
        reasons.append("acquisition_overlap_or_order")
    event_groups: dict[str, list[dict[str, Any]]] = {
        "observed_changes": [],
        "availability_transitions": [],
        "continuing_uncertainty": [],
    }
    uncertainty: list[dict[str, Any]] = []
    source_evidence: list[dict[str, Any]] = []
    for cid in sorted(
        set(old_scope["requested_course_ids"]) | set(new_scope["requested_course_ids"])
    ):
        old_entry = next((e for e in previous["courses"] if e["course"]["id"] == cid), None)
        new_entry = next((e for e in current["courses"] if e["course"]["id"] == cid), None)
        for source_name in SOURCES:
            earlier = old_entry["sources"][source_name] if old_entry is not None else None
            later = new_entry["sources"][source_name] if new_entry is not None else None
            source_evidence.append(
                {
                    "course_id": cid,
                    "source": source_name,
                    "field_comparison_supported": source_name == "assignments",
                    "previous": earlier,
                    "current": later,
                    "previous_course_observed": old_entry is not None,
                    "current_course_observed": new_entry is not None,
                    "field_comparable": source_name == "assignments"
                    and earlier is not None
                    and later is not None
                    and earlier["status"] == later["status"] == "success",
                }
            )
    if not reasons:
        old_courses = {e["course"]["id"]: e for e in previous["courses"]}
        missing_scope = sorted(
            set(old_scope["requested_course_ids"]) - set(old_scope["observed_course_ids"])
        )
        for cid in missing_scope:
            uncertainty.append({"course_id": cid, "reason": "requested_course_not_observed"})
        for new in current["courses"]:
            cid = new["course"]["id"]
            old = old_courses[cid]
            for source_name in SOURCES:
                earlier = old["sources"][source_name]
                later = new["sources"][source_name]
                if earlier["status"] != "success" or later["status"] != "success":
                    uncertainty.append(
                        {
                            "course_id": cid,
                            "source": source_name,
                            "reason": "source_not_comparable",
                            "previous_status": earlier["status"],
                            "current_status": later["status"],
                        }
                    )
                elif earlier["completeness"] != "complete" or later["completeness"] != "complete":
                    uncertainty.append(
                        {
                            "course_id": cid,
                            "source": source_name,
                            "reason": "coverage_not_established",
                        }
                    )
            old_source, new_source = old["sources"]["assignments"], new["sources"]["assignments"]
            if old_source["status"] != "success" or new_source["status"] != "success":
                continue
            old_rows: dict[str, list[dict[str, Any]]] = {}
            new_rows: dict[str, list[dict[str, Any]]] = {}
            for row in old["assignments"]:
                old_rows.setdefault(row["id"], []).append(row)
            for row in new["assignments"]:
                new_rows.setdefault(row["id"], []).append(row)
            for rid in sorted(old_rows.keys() | new_rows.keys()):
                before, after = old_rows.get(rid, []), new_rows.get(rid, [])
                if len(before) != 1 or len(after) != 1:
                    uncertainty.append(
                        {
                            "course_id": cid,
                            "assignment_id": rid,
                            "reason": "ambiguous_identity"
                            if len(before) > 1 or len(after) > 1
                            else "record_not_observed_in_both",
                        }
                    )
                    continue
                for name in ("title", "due_date", "submission_status", "score"):
                    a, b = before[0][name], after[0][name]
                    old_state, new_state = a["state"], b["state"]
                    if "unknown" in {old_state, new_state}:
                        status = "unknown_availability"
                    elif old_state == new_state == "unavailable":
                        status = "both_unavailable"
                    elif old_state != "unavailable" and new_state == "unavailable":
                        status = "field_became_unavailable"
                    elif old_state == "unavailable" and new_state != "unavailable":
                        status = "field_became_available"
                    elif old_state == new_state == "observed_null":
                        status = "observed_null_unchanged"
                    elif old_state == "observed_value" and new_state == "observed_null":
                        status = "observed_value_became_null"
                    elif old_state == "observed_null" and new_state == "observed_value":
                        status = "observed_null_became_value"
                    elif a["value"] == b["value"]:
                        status = "observed_value_unchanged"
                    else:
                        status = "observed_value_changed"
                    if status not in {"observed_value_unchanged", "observed_null_unchanged"}:
                        group = (
                            "observed_changes"
                            if status
                            in {
                                "observed_value_changed",
                                "observed_value_became_null",
                                "observed_null_became_value",
                            }
                            else "continuing_uncertainty"
                            if status in {"both_unavailable", "unknown_availability"}
                            else "availability_transitions"
                        )
                        event_groups[group].append(
                            {
                                "course_id": cid,
                                "assignment_id": rid,
                                "field": name,
                                "status": status,
                                "previous_state": old_state,
                                "current_state": new_state,
                                "provider_value_change": status
                                in {
                                    "observed_value_changed",
                                    "observed_value_became_null",
                                    "observed_null_became_value",
                                },
                            }
                        )
    for category_rows in event_groups.values():
        category_rows.sort(key=lambda e: (e["course_id"], e["assignment_id"], e["field"]))
    events = [event for category_rows in event_groups.values() for event in category_rows]
    category_counts = {name: len(category_rows) for name, category_rows in event_groups.items()}
    remaining = limit
    category_omissions: dict[str, int] = {}
    for name, category_rows in event_groups.items():
        included = min(remaining, len(category_rows))
        category_omissions[name] = len(category_rows) - included
        remaining -= included
    return {
        "kind": "projected_academic_comparison",
        "schema_version": 1,
        "offline": True,
        "origin_verified": False,
        "provider_totals_verified": False,
        "status": "incompatible" if reasons else "compared",
        "incompatibility_reasons": reasons,
        "previous_acquisition": old_scope,
        "current_acquisition": new_scope,
        "evidence_profile": current["evidence_profile"],
        "source_evidence": source_evidence,
        "supported_field_comparison_sources": ["assignments"],
        "deferred_field_comparison_sources": ["grades", "announcements"],
        "event_category_counts": category_counts,
        "event_category_omitted_by_limit": category_omissions,
        "event_count": len(events),
        "events_omitted_by_limit": max(0, len(events) - limit),
        "events": events[:limit],
        "uncertainty_count": len(uncertainty),
        "uncertainty_omitted_by_limit": max(0, len(uncertainty) - limit),
        "uncertainty": uncertainty[:limit],
    }
