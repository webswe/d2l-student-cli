"""Offline analysis of an explicit sequence of saved ``snapshot --json`` files.

The only I/O is the bounded read of the files the caller names, through the unchanged
``snapshot_compare`` loader. There is no second parser and no second comparison engine:
each pair of chronologically adjacent snapshots goes through ``compare_snapshots`` and the
result is condensed with ``summarize_comparison``.

Evidence rules (see docs/SNAPSHOT_HISTORY.md):

* Order comes only from each file's validated ``generated_at`` instant, never from file names
  or the order given. Equal instants are refused rather than ordered arbitrarily.
* Only *consecutive* saved snapshots are compared. Nothing is inferred about what happened
  between two captures, and a record absent from a newer snapshot is never called deleted.
* Snapshot schema v1 carries no provider origin, so matching course ids never prove that the
  files describe the same Brightspace origin. The report always says so.
* Change events are not unique records: the aggregate reports both and labels them.
* Concise output never contains record values (grades, bodies) - only field names.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.snapshot_compare import (
    SOURCES,
    CompareInputError,
    _clean,
    compare_snapshots,
    load_snapshot_document,
    summarize_comparison,
)

SCHEMA_VERSION = 1
KIND = "snapshot_history"
MIN_SNAPSHOTS = 2
MAX_SNAPSHOTS = 20
MAX_TOTAL_RECORDS = 400_000
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_CHANGES_PER_TRANSITION = 200
LIST_LIMIT = 20
MAX_COURSE_FILTERS = 20

_EVENT_STATUSES = (
    "changed",
    "newly_observed",
    "not_observed",
    "ambiguous",
    "unknown_due_to_incomplete_source",
)
_DIFFERENCE_STATUSES = ("changed", "newly_observed", "not_observed")

ORIGIN_NOTE = (
    "Snapshot files carry no provider-origin identifier, so matching course ids do not prove the "
    "files describe the same Brightspace origin. Same-origin continuity is not verified."
)
COUNTING_NOTE = (
    "Change events are counted per transition and can repeat the same record; unique counts "
    "treat one course/record key (a grade label is not an identity) as one record."
)
EVIDENCE_NOTE = (
    "Each transition compares two saved snapshots only. Nothing is inferred about the time "
    "between captures, and an absent record is not proof of deletion."
)


class HistoryInputError(CompareInputError):
    """Fixed failure code, optionally with the 1-based position of the offending input."""

    def __init__(self, code: str, position: int | None = None) -> None:
        super().__init__(code)
        self.position = position


def _safe(value: str | None) -> str | None:
    """Saved text is already control-stripped by the comparison engine; also drop URL text."""
    return None if value is None else omit_urls(value)


def _parse_instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        raise HistoryInputError("invalid_timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise HistoryInputError("invalid_timestamp")
    return parsed


def _size(path: Path) -> int:
    try:
        return os.lstat(path).st_size
    except (OSError, ValueError):
        raise CompareInputError("file_unreadable") from None


def _record_count(document: dict[str, Any]) -> int:
    return sum(
        len(c[k])
        for c in document["courses"]
        for k in ("assignments", "grade_items", "announcements")
    )


def order_snapshots(paths: list[Path]) -> list[tuple[int, Path, datetime, str]]:
    """First pass: validate every file, keep only (position, path, instant, text) - not the data.

    Enforces the count bounds before any file is read and the aggregate byte/record bounds while
    reading. Raises ``HistoryInputError`` (with the 1-based input position where known).
    """
    if len(paths) < MIN_SNAPSHOTS:
        raise HistoryInputError("too_few_snapshots")
    if len(paths) > MAX_SNAPSHOTS:
        raise HistoryInputError("too_many_snapshots")
    seen: list[tuple[int, Path, datetime, str]] = []
    total_bytes = total_records = 0
    for position, path in enumerate(paths, start=1):
        try:
            total_bytes += _size(path)
            if total_bytes > MAX_TOTAL_BYTES:
                raise HistoryInputError("aggregate_too_large")
            document = load_snapshot_document(path)
            total_records += _record_count(document)
            if total_records > MAX_TOTAL_RECORDS:
                raise HistoryInputError("aggregate_too_large")
            stamp = document["generated_at"]
            seen.append((position, path, _parse_instant(stamp), stamp))
        except HistoryInputError as exc:
            raise HistoryInputError(exc.code, exc.position or position) from None
        except CompareInputError as exc:
            raise HistoryInputError(exc.code, position) from None
    instants = [s[2] for s in seen]
    if len(set(instants)) != len(instants):
        raise HistoryInputError("duplicate_timestamp")
    return sorted(seen, key=lambda s: s[2])


def _change_entries(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Flat, value-free list of events: field *names* only, never grade or body values."""
    events: list[dict[str, Any]] = []
    for course in result["courses"]:
        ref = {"id": course["course"]["id"], "code": _safe(course["course"]["code"])}
        if course["presence"] != "both":
            events.append(
                {
                    "course": ref,
                    "source": None,
                    "status": course["status"],
                    "presence": course["presence"],
                    "key": None,
                    "label": None,
                    "fields": [],
                }
            )
            continue
        for change in course["changes"]:
            events.append(
                {
                    "course": ref,
                    "source": change["source"],
                    "status": change["status"],
                    "presence": "both",
                    "key": change["key"],
                    "label": _safe(change["label"]),
                    "fields": [f["field"] for f in change.get("fields", [])],
                }
            )
    return events


def _filter_result(
    result: dict[str, Any], courses: tuple[str, ...], sources: tuple[str, ...]
) -> dict[str, Any]:
    """Narrow an existing comparison result locally (no re-comparison)."""
    if not courses and set(sources) == set(SOURCES):
        return result
    kept: list[dict[str, Any]] = []
    for course in result["courses"]:
        if courses and course["course"]["id"] not in courses:
            continue
        copy = dict(course)
        copy["sources"] = {s: m for s, m in course["sources"].items() if s in sources}
        copy["changes"] = [c for c in course["changes"] if c["source"] in sources]
        kept.append(copy)
    return {**result, "courses": kept}


def _transition(
    index: int,
    older: dict[str, Any],
    newer: dict[str, Any],
    old_meta: dict[str, Any],
    new_meta: dict[str, Any],
    courses: tuple[str, ...],
    sources: tuple[str, ...],
) -> dict[str, Any]:
    result = _filter_result(compare_snapshots(older, newer), courses, sources)
    digest = summarize_comparison(result)
    events = _change_entries(result)
    affected = [_safe(label) or "" for label in digest["courses_affected"]]
    incomparable = [
        {**entry, "course": _safe(entry["course"]) or ""}
        for entry in digest["incomparable_sources"]
    ]
    return {
        "index": index,
        "old": old_meta,
        "new": new_meta,
        "differences_observed": digest["differences_observed"],
        "by_status": digest["by_status"],
        "by_source": digest["by_source"],
        "courses_affected_count": len(affected),
        "courses_affected": affected[:LIST_LIMIT],
        "incomparable_source_count": len(incomparable),
        "incomparable_sources": incomparable[:LIST_LIMIT],
        "contains_uncertainty": digest["contains_uncertainty"],
        "changes": events[:MAX_CHANGES_PER_TRANSITION],
        "changes_omitted": max(0, len(events) - MAX_CHANGES_PER_TRANSITION),
    }


def _meta(position: int, order: int, document: dict[str, Any]) -> dict[str, Any]:
    return {
        "order": order,
        "supplied_position": position,
        "generated_at": _clean(document["generated_at"]),
        "partial": document["partial"],
        "requested_sources": list(document["requested_sources"]),
        "course_count": len(document["courses"]),
    }


def history_json(
    paths: list[Path],
    *,
    courses: tuple[str, ...] = (),
    sources: tuple[str, ...] = SOURCES,
) -> dict[str, Any]:
    """Build the ``snapshot_history`` v1 payload from explicitly supplied files."""
    if len(courses) > MAX_COURSE_FILTERS or any(
        not c.isascii() or not c.isdecimal() for c in courses
    ):
        raise ValueError("invalid course filter")
    if not sources or len(set(sources)) != len(sources) or any(s not in SOURCES for s in sources):
        raise ValueError("unsupported or repeated source")
    chosen = tuple(s for s in SOURCES if s in sources)
    ordered = order_snapshots(paths)

    snapshots: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    previous_meta: dict[str, Any] | None = None
    for order, (position, path, instant, stamp) in enumerate(ordered, start=1):
        try:
            document = load_snapshot_document(path)
        except CompareInputError as exc:
            raise HistoryInputError(exc.code, position) from None
        # The file may have been replaced since the first pass; refuse rather than mix data.
        if document["generated_at"] != stamp or _parse_instant(document["generated_at"]) != instant:
            raise HistoryInputError("file_changed", position)
        meta = _meta(position, order, document)
        snapshots.append(meta)
        if previous is not None and previous_meta is not None:
            transitions.append(
                _transition(
                    len(transitions) + 1, previous, document, previous_meta, meta, courses, chosen
                )
            )
        previous, previous_meta = document, meta
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "offline": True,
        "origin_verified": False,
        "origin_note": ORIGIN_NOTE,
        "evidence_note": EVIDENCE_NOTE,
        "filters": {"courses": list(courses) or None, "sources": list(chosen)},
        "snapshot_count": len(snapshots),
        "snapshots": snapshots,
        "period": {
            "oldest_generated_at": snapshots[0]["generated_at"],
            "newest_generated_at": snapshots[-1]["generated_at"],
        },
        "transition_count": len(transitions),
        "transitions": transitions,
        "summary": _aggregate(transitions),
        "has_uncertainty": any(t["contains_uncertainty"] for t in transitions),
    }


def _aggregate(transitions: list[dict[str, Any]]) -> dict[str, Any]:
    events = {s: 0 for s in _EVENT_STATUSES}
    by_source = {src: {s: 0 for s in _EVENT_STATUSES} for src in SOURCES}
    unique: dict[str, set[tuple[str, str]]] = {src: set() for src in SOURCES}
    incomparable = 0
    for t in transitions:
        incomparable += t["incomparable_source_count"]
        for src, counts in t["by_source"].items():
            for status in _EVENT_STATUSES:
                by_source[src][status] += counts.get(status, 0)
                events[status] += counts.get(status, 0)
        for change in t["changes"]:
            if change["source"] and change["status"] in _DIFFERENCE_STATUSES:
                key = change["key"] or {}
                unique[change["source"]].add(
                    (change["course"]["id"], str(next(iter(key.values()), "")))
                )
    return {
        "change_events": events,
        "change_events_by_source": by_source,
        "unique_records_with_observed_changes": {s: len(v) for s, v in unique.items()},
        "unique_counts_cover_listed_changes_only": any(t["changes_omitted"] for t in transitions),
        "incomparable_source_events": incomparable,
        "counting_note": COUNTING_NOTE,
    }


# ------------------------------------------------------------------ rendering


def render_history(payload: dict[str, Any], *, markdown: bool) -> str:
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    out: list[str] = []

    def heading(text: str, level: int) -> None:
        out.append(f"{'#' * level} {text}" if markdown else text)
        if markdown:
            out.append("")

    heading("Academic snapshot history (offline; saved files only)", 1)
    period = payload["period"]
    out.append(
        f"Snapshots: {payload['snapshot_count']} (oldest {esc(period['oldest_generated_at'])}; "
        f"newest {esc(period['newest_generated_at'])})."
    )
    out.append(f"Comparisons: {payload['transition_count']} (consecutive pairs only).")
    flt = payload["filters"]
    if flt["courses"] or len(flt["sources"]) < len(SOURCES):
        out.append(
            f"Filters: courses {', '.join(flt['courses']) if flt['courses'] else 'all'}; "
            f"sources {', '.join(flt['sources'])}."
        )
    out.append(payload["origin_note"])
    out.append(payload["evidence_note"])
    out.append("")
    heading("Chronological order", 2)
    for snap in payload["snapshots"]:
        out.append(
            f"- {snap['order']}. {esc(snap['generated_at'])} (input {snap['supplied_position']}; "
            f"partial={str(snap['partial']).lower()}; {snap['course_count']} course(s))"
        )
    out.append("")
    for t in payload["transitions"]:
        span = f"{esc(t['old']['generated_at'])} -> {esc(t['new']['generated_at'])}"
        heading(f"Transition {t['index']}: {span}", 2)
        status = t["by_status"]
        out.append(
            f"Observed differences: {t['differences_observed']} (changed {status['changed']}, "
            f"newly observed {status['newly_observed']}, "
            f"not observed in newer {status['not_observed']})."
        )
        for src in SOURCES:
            counts = t["by_source"][src]
            parts = [
                f"{counts[k]} {k.replace('_', ' ')}"
                for k in ("changed", "newly_observed", "not_observed")
                if counts[k]
            ]
            if parts:
                out.append(f"  {src}: " + ", ".join(parts))
        if status["ambiguous"]:
            out.append(
                f"Ambiguous (repeated identity, not compared by value): {status['ambiguous']}."
            )
        if status["unknown_due_to_incomplete_source"]:
            out.append(
                f"Missing without proof of removal (coverage not proven complete): "
                f"{status['unknown_due_to_incomplete_source']}."
            )
        if t["courses_affected_count"]:
            more = t["courses_affected_count"] - len(t["courses_affected"])
            out.append(
                f"Courses affected ({t['courses_affected_count']}): "
                + ", ".join(esc(c) for c in t["courses_affected"])
                + (f", and {more} more" if more else "")
            )
        if t["incomparable_source_count"]:
            out.append(
                f"Could not be compared ({t['incomparable_source_count']} source comparison(s)):"
            )
            for entry in t["incomparable_sources"][:10]:
                out.append(f"  {esc(entry['course'])} {entry['source']}: {esc(entry['reason'])}")
        out.append("")
    summary = payload["summary"]
    heading("All transitions", 2)
    events = summary["change_events"]
    out.append(
        "Change events (a record can appear in several transitions): "
        f"changed {events['changed']}, newly observed {events['newly_observed']}, "
        f"not observed in newer {events['not_observed']}."
    )
    unique = summary["unique_records_with_observed_changes"]
    out.append(
        "Unique records with an observed change: "
        + ", ".join(f"{src} {unique[src]}" for src in SOURCES)
        + (
            " (listed changes only; some were omitted)."
            if summary["unique_counts_cover_listed_changes_only"]
            else "."
        )
    )
    out.append(
        f"Source comparisons that could not be made: {summary['incomparable_source_events']}."
    )
    if payload["has_uncertainty"]:
        out.append(
            "Coverage warning: some sources failed, were not requested, lacked complete-coverage "
            "evidence or had repeated identities; treat absences as unknown."
        )
    out.append(
        "Displayed grade strings are not official grade calculations. This is an observation of "
        "saved files, not an authoritative Brightspace audit record."
    )
    return "\n".join(out) + "\n"
