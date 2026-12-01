"""Offline timeline of ONE assignment or announcement across saved snapshot files.

Built on the Session XV history pipeline: ``order_snapshots`` (bounded, validated, chronological,
duplicate-instant refusal) and a memory-bounded second pass that holds at most two *reduced*
documents (only the selected record) at a time. Adjacent transitions are decided by the existing
``compare_snapshots`` engine run on those reduced documents, so statuses and the evidence rules for
absent records are exactly the comparison command's - there is no second comparison engine.

Identity is ``(course id, provider record id)`` only. Titles are never identities, and grade items
(no provider identity) are refused. Each snapshot gets one explicit observation state; absence is
never collapsed into one "missing" bucket and never called deletion. Snapshot schema v1 has no
provider origin, so ``origin_verified`` is always false.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import (
    _STRONGEST_COVERAGE,
    CompareInputError,
    _clean,
    compare_snapshots,
    load_snapshot_document,
)
from d2l_cli.snapshot_history import (
    EVIDENCE_NOTE,
    ORIGIN_NOTE,
    HistoryInputError,
    _meta,
    _parse_instant,
    _safe,
    order_snapshots,
)

SCHEMA_VERSION = 1
KIND = "snapshot_record_timeline"
TIMELINE_SOURCES = ("assignments", "announcements")
_ID_KEY = {"assignments": "id", "announcements": "announcement_id"}
_RECORDS = {"assignments": "assignments", "announcements": "announcements"}

UNAVAILABLE_STATES = ("course_not_present", "source_failed", "source_not_requested")
MISSING_STATES = ("not_observed", "missing_insufficient_evidence")
_FIELD_LABELS = {
    "name": "Title",
    "title": "Title",
    "due_date": "Displayed due date",
    "submission_status": "Submission status",
    "score": "Score",
    "body": "Body (content not shown)",
}
_STATE_TEXT = {
    "observed": "Observed",
    "not_observed": "Not observed (the read carried the strongest coverage evidence)",
    "missing_insufficient_evidence": (
        "Not found; coverage evidence is insufficient to establish absence"
    ),
    "ambiguous": "Ambiguous: this identity appears more than once",
    "source_failed": "Source failed when saved; the record's state cannot be determined",
    "source_not_requested": "Source was not requested when saved; the record's state is unknown",
    "course_not_present": "Course not present in this snapshot",
}
TIMELINE_NOTE = (
    "This is an analysis of the supplied saved files, not a verified Brightspace audit history. "
    "A record first seen in a file is not thereby newly created, one that stops appearing is not "
    "thereby deleted, and nothing is inferred about edits between captures."
)


GRADE_UNSUPPORTED = (
    "grade items have no provider identity and cannot be traced; use assignments or announcements"
)


class TimelineSelectionError(ValueError):
    """The requested record kind cannot be traced (fixed, safe message)."""


def _values(source: str, record: dict[str, Any]) -> dict[str, Any]:
    if source == "assignments":
        return {
            "title": _safe(_clean(record.get("name"))),
            "due_date": _safe(_clean(record.get("due_date"))),
            "submission_status": _safe(_clean(record.get("submission_status"))),
            "score": _safe(_clean(record.get("score"))),
        }
    body = record.get("body")
    return {
        "title": _safe(_clean(record.get("title"))),
        "body_present": isinstance(body, str) and bool(body.strip()),
    }


def _observe(
    document: dict[str, Any], course_id: str, source: str, record_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (observation facts, reduced document holding only the selected record)."""
    reduced: dict[str, Any] = {
        "generated_at": document["generated_at"],
        "partial": document["partial"],
        "requested_sources": document["requested_sources"],
        "courses": [],
    }
    entry = next((c for c in document["courses"] if c["course"]["id"] == course_id), None)
    if entry is None:
        return {
            "state": "course_not_present",
            "course": None,
            "source_state": None,
            "record": None,
            "match_count": 0,
        }, reduced
    state = entry["sources"][source]
    shown_state = {
        "status": state["status"],
        "completeness": _safe(_clean(state.get("completeness"))),
        "error_code": _safe(_clean(state.get("error_code"))),
    }
    course = {
        "code": _safe(_clean(entry["course"]["code"])),
        "name": _safe(_clean(entry["course"]["name"])),
    }
    matches = [r for r in entry[_RECORDS[source]] if r.get(_ID_KEY[source]) == record_id]
    reduced_entry: dict[str, Any] = {
        "course": entry["course"],
        "sources": entry["sources"],
        "assignments": [],
        "grade_items": [],
        "announcements": [],
    }
    reduced_entry[_RECORDS[source]] = matches if state["status"] == "success" else []
    reduced["courses"].append(reduced_entry)
    facts: dict[str, Any] = {
        "course": course,
        "source_state": shown_state,
        "record": None,
        "match_count": len(matches) if state["status"] == "success" else 0,
    }
    if state["status"] == "failed":
        facts["state"] = "source_failed"
    elif state["status"] == "not_requested":
        facts["state"] = "source_not_requested"
    elif len(matches) > 1:
        facts["state"] = "ambiguous"
    elif len(matches) == 1:
        facts["state"] = "observed"
        facts["record"] = _values(source, matches[0])
    elif state.get("completeness") == _STRONGEST_COVERAGE:
        facts["state"] = "not_observed"
    else:
        facts["state"] = "missing_insufficient_evidence"
    return facts, reduced


def _transition(
    index: int, older: dict[str, Any], newer: dict[str, Any], course_id: str, source: str
) -> dict[str, Any]:
    result = compare_snapshots(older, newer)
    base: dict[str, Any] = {
        "index": index,
        "from_order": index,
        "to_order": index + 1,
        "reason": None,
        "changes": [],
        "note": None,
    }
    entry = next((c for c in result["courses"] if c["course"]["id"] == course_id), None)
    if entry is None:
        return {**base, "result": "course_absent_in_both"}
    if entry["presence"] != "both":
        return {**base, "result": "course_" + entry["presence"], "note": entry.get("note")}
    meta = entry["sources"][source]
    if meta["comparison"] != "compared":
        return {**base, "result": "incomparable", "reason": meta.get("reason")}
    found = [c for c in entry["changes"] if c["source"] == source]
    if not found:
        both = meta.get("unchanged_count", 0) == 1
        return {**base, "result": "unchanged" if both else "not_present_in_either"}
    change = found[0]
    out = {
        **base,
        "result": change["status"],
        "reason": change.get("reason"),
        "note": change.get("note"),
    }
    for f in change.get("fields", []):
        item: dict[str, Any] = {"field": f["field"]}
        if f.get("changed"):
            item["changed"] = True
        else:
            item["old"], item["new"] = _safe(f["old"]), _safe(f["new"])
        out["changes"].append(item)
    return out


def timeline_json(
    paths: list[Path], *, course_id: str, source: str, record_id: str
) -> dict[str, Any]:
    """Build the ``snapshot_record_timeline`` v1 payload from explicitly supplied files."""
    if source == "grades":
        raise TimelineSelectionError(GRADE_UNSUPPORTED)
    if source not in TIMELINE_SOURCES:
        raise TimelineSelectionError("source must be assignments or announcements")
    ordered = order_snapshots(paths)

    observations: list[dict[str, Any]] = []
    transitions: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for order, (position, path, instant, stamp) in enumerate(ordered, start=1):
        try:
            document = load_snapshot_document(path)
        except CompareInputError as exc:
            raise HistoryInputError(exc.code, position) from None
        if document["generated_at"] != stamp or _parse_instant(document["generated_at"]) != instant:
            raise HistoryInputError("file_changed", position)
        facts, reduced = _observe(document, course_id, source, record_id)
        meta = _meta(position, order, document)
        observations.append(
            {
                "order": order,
                "supplied_position": position,
                "generated_at": meta["generated_at"],
                "partial": meta["partial"],
                **facts,
            }
        )
        if previous is not None:
            transitions.append(
                _transition(len(transitions) + 1, previous, reduced, course_id, source)
            )
        previous = reduced
        del document  # only the reduced document is kept between iterations
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "offline": True,
        "origin_verified": False,
        "origin_note": ORIGIN_NOTE,
        "evidence_note": EVIDENCE_NOTE,
        "timeline_note": TIMELINE_NOTE,
        "record": {
            "course_id": course_id,
            "source": source,
            "record_id": record_id,
            "identity": "course id + provider record id (titles are never identities)",
        },
        "snapshot_count": len(observations),
        "observations": observations,
        "transition_count": len(transitions),
        "transitions": transitions,
        "summary": _summary(observations, transitions),
        "has_uncertainty": _uncertain(observations, transitions),
    }


def _uncertain(observations: list[dict[str, Any]], transitions: list[dict[str, Any]]) -> bool:
    risky = {"incomparable", "unknown_due_to_incomplete_source", "ambiguous"}
    return any(o["state"] not in ("observed", "not_observed") for o in observations) or any(
        t["result"] in risky for t in transitions
    )


def _summary(
    observations: list[dict[str, Any]], transitions: list[dict[str, Any]]
) -> dict[str, Any]:
    states: dict[str, int] = {}
    for o in observations:
        states[o["state"]] = states.get(o["state"], 0) + 1
    results: dict[str, int] = {}
    for t in transitions:
        results[t["result"]] = results.get(t["result"], 0) + 1
    seen = gap = False
    reappeared = False
    for o in observations:
        if o["state"] == "observed":
            reappeared = reappeared or (seen and gap)
            seen, gap = True, False
        elif seen:
            gap = True
    return {
        "observed_snapshots": states.get("observed", 0),
        "observation_states": states,
        "unavailable_snapshots": sum(states.get(s, 0) for s in UNAVAILABLE_STATES),
        "missing_snapshots": sum(states.get(s, 0) for s in MISSING_STATES),
        "ambiguous_snapshots": states.get("ambiguous", 0),
        "observed_field_changes": sum(len(t["changes"]) for t in transitions),
        "transitions_by_result": results,
        "reappeared_after_gap": reappeared,
    }


# ------------------------------------------------------------------ rendering

_TRANSITION_TEXT = {
    "unchanged": "No change between the two saved observations.",
    "changed": "Observed field change(s):",
    "newly_observed": "First observed here (this is not evidence the record was newly created).",
    "not_observed": "Not observed; both reads carried the strongest coverage evidence "
    "(this is not proof of deletion).",
    "unknown_due_to_incomplete_source": (
        "Missing without proof of removal (coverage not proven complete)."
    ),
    "ambiguous": "Ambiguous: the identity appears more than once, so values were not compared.",
    "incomparable": "Could not be compared",
    "course_only_in_newer": "The course appears only in the newer snapshot.",
    "course_only_in_older": "The course appears only in the older snapshot.",
    "course_absent_in_both": "The course is absent from both snapshots.",
    "not_present_in_either": "The record is absent from both snapshots.",
}


def render_timeline(payload: dict[str, Any], *, markdown: bool) -> str:
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    out: list[str] = []

    def heading(text: str, level: int) -> None:
        out.append(f"{'#' * level} {text}" if markdown else text)
        if markdown:
            out.append("")

    rec = payload["record"]
    heading("Academic record timeline (offline; saved files only)", 1)
    out.append(f"Course: {esc(rec['course_id'])}")
    out.append(f"Source: {rec['source']}")
    out.append(f"Record ID: {esc(rec['record_id'])}")
    out.append(f"Snapshots: {payload['snapshot_count']}")
    out.append("Origin verified: no")
    out.append(payload["origin_note"])
    out.append("")
    observations, transitions = payload["observations"], payload["transitions"]
    for i, obs in enumerate(observations):
        heading(f"{obs['order']}. {esc(obs['generated_at'])} (input {obs['supplied_position']})", 2)
        out.append(f"  {_STATE_TEXT[obs['state']]}")
        record = obs["record"]
        if record is not None:
            for key in ("title", "due_date", "submission_status", "score"):
                if key in record:
                    label = _FIELD_LABELS["name" if key == "title" else key]
                    out.append(f"  {label}: {esc(record[key])}")
            if "body_present" in record:
                out.append(
                    f"  Body: {'present (not shown)' if record['body_present'] else 'none saved'}"
                )
        src = obs["source_state"]
        if src is not None and src["status"] == "failed":
            out.append(f"  Saved error code: {esc(src['error_code'])}")
        if src is not None and src["status"] == "success":
            out.append(f"  Source completeness when saved: {esc(src['completeness'])}")
        if i < len(transitions):
            t = transitions[i]
            out.append(
                f"  -> {_TRANSITION_TEXT[t['result']]}"
                + (f": {esc(t['reason'])}" if t["result"] == "incomparable" else "")
            )
            for change in t["changes"]:
                label = _FIELD_LABELS.get(change["field"], change["field"])
                if change.get("changed"):
                    out.append(f"     {label} changed")
                else:
                    out.append(
                        f"     {label} changed: {esc(change['old'])} -> {esc(change['new'])}"
                    )
        out.append("")
    heading("Summary", 2)
    s = payload["summary"]
    out.append(
        f"  {s['observed_field_changes']} observed field change(s) across "
        f"{payload['transition_count']} transition(s)"
    )
    out.append(
        f"  {s['observed_snapshots']} of {payload['snapshot_count']} snapshot(s) observed "
        "the record"
    )
    if s["unavailable_snapshots"]:
        out.append(f"  {s['unavailable_snapshots']} snapshot(s) with unavailable evidence")
    if s["missing_snapshots"]:
        out.append(f"  {s['missing_snapshots']} snapshot(s) where the record was not found")
    if s["ambiguous_snapshots"]:
        out.append(f"  {s['ambiguous_snapshots']} snapshot(s) with an ambiguous identity")
    if s["reappeared_after_gap"]:
        out.append(
            "  The record was observed again after a gap; what happened in between is unknown."
        )
    if s["observed_snapshots"] == 0:
        out.append(
            "  The record was not observed in any supplied snapshot; this does not prove "
            "it does not exist."
        )
    if payload["has_uncertainty"]:
        out.append("  Some evidence is uncertain; treat absences as unknown.")
    out.append("")
    out.append(payload["timeline_note"])
    return "\n".join(out) + "\n"
