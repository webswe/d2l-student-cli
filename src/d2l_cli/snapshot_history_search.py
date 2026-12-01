"""Offline search across an explicit sequence of saved ``snapshot --json`` files.

Reuses the Session XV pipeline (``order_snapshots``: bounded, validated, chronological, equal
instants refused) and the unchanged bounded loader; there is no second parser, comparison engine
or exporter. Documents are processed one at a time, so memory is bounded by the number of
*matched* records (capped), not by the size of the inputs.

Passes over the files (each re-checks that the file did not change):

1. ``order_snapshots`` validates every file and keeps only its timestamp.
2. Matching: query hits are collected - provider keys for assignments and announcements, and
   individual observations for grade items - plus per-snapshot source coverage.
3. Presence: for the *matched keys only*, every snapshot is read again to learn where the same
   provider record appears (under any title), so a record renamed between captures keeps its
   identity and a title that stops matching is not mistaken for absence.

Evidence rules:

* Identity is ``(course id, provider record id)`` for assignments and announcements. Two records
  with different ids are never merged, whatever their titles.
* Grade items have no provider identity. Each matching grade observation is reported on its own
  with its saved position; labels and positions are never joined across snapshots.
* No match in a snapshot is not evidence a record did not exist in Brightspace. Failed and not
  requested sources, absent courses and unproven coverage are reported as such.
* Snapshot schema v1 has no provider origin, so ``origin_verified`` is always false.
* Announcement bodies are matched but never printed; no value of a grade is printed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from d2l_cli.academic_views import terminal_field
from d2l_cli.markdown_report import inert_markdown_text
from d2l_cli.snapshot_compare import (
    _STRONGEST_COVERAGE,
    SOURCES,
    CompareInputError,
    _clean,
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
from d2l_cli.text_search import text_matches

SCHEMA_VERSION = 1
KIND = "snapshot_history_search"
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_COURSE_FILTERS = 20
MAX_TRACKED_RECORDS = 20_000
MAX_GRADE_OBSERVATIONS = 20_000
MAX_NAMES = 5
_ID_KEY = {"assignments": "id", "announcements": "announcement_id"}
_RECORDS = {"assignments": "assignments", "grades": "grade_items", "announcements": "announcements"}
_LABELS = {"assignments": "assignment", "grades": "grade item", "announcements": "announcement"}

SEARCH_NOTE = (
    "No match in a snapshot is not evidence that a record did not exist in Brightspace: sources "
    "can fail, be unrequested or lack complete-coverage evidence, and a record can be renamed."
)
GRADE_NOTE = (
    "Grade items have no provider identity: each matching grade observation is listed on its own "
    "with its saved position and is not followed across snapshots."
)
TIMELINE_TEMPLATE = (
    "d2l snapshot timeline <the same snapshot files> --course {course} --source {source} --id {id}"
)


def is_numeric_id(value: object) -> bool:
    """Local check (ASCII digits only) so this offline module imports no provider code."""
    return isinstance(value, str) and value.isascii() and value.isdecimal()


def _coverage_state(state: dict[str, Any]) -> str:
    if state["status"] == "failed":
        return "source_failed"
    if state["status"] == "not_requested":
        return "source_not_requested"
    return (
        "read_ok_boundary"
        if state.get("completeness") == _STRONGEST_COVERAGE
        else "read_ok_unknown"
    )


def _label(source: str, record: dict[str, Any]) -> str:
    key = {"assignments": "name", "grades": "label", "announcements": "title"}[source]
    return _safe(_clean(record.get(key))) or "(untitled)"


def _matches(source: str, record: dict[str, Any], query: str) -> tuple[bool, tuple[str, ...]]:
    if source == "assignments":
        hit = text_matches(query, record["name"])
        return hit, ("title",) if hit else ()
    if source == "grades":
        hit = text_matches(query, record["label"])
        return hit, ("label",) if hit else ()
    in_title = text_matches(query, record["title"])
    in_body = text_matches(query, record.get("body"))
    where = tuple(n for n, h in (("title", in_title), ("body", in_body)) if h)
    return bool(where), where


def _selected(document: dict[str, Any], courses: tuple[str, ...]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = document["courses"]
    return [c for c in entries if not courses or c["course"]["id"] in courses]


def history_search_json(
    paths: list[Path],
    *,
    query: str,
    courses: tuple[str, ...] = (),
    sources: tuple[str, ...] = SOURCES,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Build the ``snapshot_history_search`` v1 payload. ``query`` must already be normalized."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit out of range")
    if len(courses) > MAX_COURSE_FILTERS or any(not is_numeric_id(c) for c in courses):
        raise ValueError("invalid course filter")
    if not sources or len(set(sources)) != len(sources) or any(s not in SOURCES for s in sources):
        raise ValueError("unsupported or repeated source")
    chosen = tuple(s for s in SOURCES if s in sources)
    ordered = order_snapshots(paths)

    def load(order: int, entry: tuple[int, Path, Any, str]) -> dict[str, Any]:
        position, path, instant, stamp = entry
        try:
            document = load_snapshot_document(path)
        except CompareInputError as exc:
            raise HistoryInputError(exc.code, position) from None
        if document["generated_at"] != stamp or _parse_instant(document["generated_at"]) != instant:
            raise HistoryInputError("file_changed", position)
        return document

    # ---- pass 2: matches and coverage (one document in memory at a time)
    tracked: set[tuple[str, str, str]] = set()
    grade_hits: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    coverage: list[dict[tuple[str, str], str]] = []
    for order, entry in enumerate(ordered, start=1):
        document = load(order, entry)
        meta = _meta(entry[0], order, document)
        cov: dict[tuple[str, str], str] = {}
        tally = {
            s: {"read_ok": 0, "failed": 0, "not_requested": 0, "unknown_completeness": 0}
            for s in chosen
        }
        present = {c["course"]["id"] for c in document["courses"]}
        for course in _selected(document, courses):
            cid = course["course"]["id"]
            for source in chosen:
                state = course["sources"][source]
                code = _coverage_state(state)
                cov[(cid, source)] = code
                t = tally[source]
                if state["status"] == "success":
                    t["read_ok"] += 1
                    t["unknown_completeness"] += code == "read_ok_unknown"
                    for index, record in enumerate(course[_RECORDS[source]]):
                        hit, _ = _matches(source, record, query)
                        if not hit:
                            continue
                        if source == "grades":
                            if len(grade_hits) >= MAX_GRADE_OBSERVATIONS:
                                raise HistoryInputError("too_many_matches")
                            grade_hits.append(
                                {
                                    "order": order,
                                    "course": cid,
                                    "code": _safe(_clean(course["course"]["code"])),
                                    "position": index,
                                    "label": _label("grades", record),
                                }
                            )
                        else:
                            tracked.add((source, cid, record[_ID_KEY[source]]))
                            if len(tracked) > MAX_TRACKED_RECORDS:
                                raise HistoryInputError("too_many_matches")
                elif state["status"] == "failed":
                    t["failed"] += 1
                else:
                    t["not_requested"] += 1
        snapshots.append(
            {
                **meta,
                "coverage": tally,
                "courses_absent": sorted(c for c in courses if c not in present)
                if courses
                else None,
            }
        )
        coverage.append(cov)
        del document

    # ---- pass 3: where do the matched provider keys appear (under any title)?
    seen: dict[tuple[str, str, str], list[dict[str, Any]]] = {k: [] for k in tracked}
    codes: dict[tuple[str, str], str] = {}
    if tracked:
        for order, entry in enumerate(ordered, start=1):
            document = load(order, entry)
            for course in _selected(document, courses):
                cid = course["course"]["id"]
                codes[(cid, "code")] = _safe(_clean(course["course"]["code"])) or ""
                for source in chosen:
                    if source == "grades" or course["sources"][source]["status"] != "success":
                        continue
                    per_order: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
                    for record in course[_RECORDS[source]]:
                        key = (source, cid, record[_ID_KEY[source]])
                        if key in tracked:
                            hit, where = _matches(source, record, query)
                            per_order.setdefault(key, []).append(
                                {
                                    "order": order,
                                    "label": _label(source, record),
                                    "matched": hit,
                                    "where": where,
                                }
                            )
                    for key, found in per_order.items():
                        seen[key].append({**found[0], "count": len(found)})
            del document

    results = _results(tracked, seen, grade_hits, coverage, codes, len(ordered))
    shown = results[:limit]
    matching_observations = sum(r["matched_snapshot_count"] for r in results)
    unique_by_source = {
        s: sum(1 for r in results if r["kind"] == "record" and r["source"] == s)
        for s in chosen
        if s != "grades"
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "offline": True,
        "origin_verified": False,
        "origin_note": ORIGIN_NOTE,
        "evidence_note": EVIDENCE_NOTE,
        "search_note": SEARCH_NOTE,
        "grade_note": GRADE_NOTE if "grades" in chosen else None,
        "filters": {
            "query_applied": True,
            "courses": list(courses) or None,
            "sources": list(chosen),
            "limit": limit,
        },
        "snapshot_count": len(snapshots),
        "snapshots": snapshots,
        "period": {
            "oldest_generated_at": snapshots[0]["generated_at"],
            "newest_generated_at": snapshots[-1]["generated_at"],
        },
        "summary": {
            "unique_records_matched": sum(unique_by_source.values()),
            "unique_records_by_source": unique_by_source,
            "grade_observations_matched": len(grade_hits),
            "matching_observations": matching_observations,
            "returned_results": len(shown),
            "omitted_by_limit": len(results) - len(shown),
        },
        "results": shown,
        "has_uncertainty": any(
            u["state"] not in ("not_found_boundary_evidence",)
            for r in results
            for u in r["unobserved_in"]
        ),
    }


def _results(
    tracked: set[tuple[str, str, str]],
    seen: dict[tuple[str, str, str], list[dict[str, Any]]],
    grade_hits: list[dict[str, Any]],
    coverage: list[dict[tuple[str, str], str]],
    codes: dict[tuple[str, str], str],
    snapshot_count: int,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in tracked:
        source, cid, rid = key
        found = sorted(seen[key], key=lambda f: f["order"])
        names: list[str] = []
        for f in found:
            if f["label"] not in names and len(names) < MAX_NAMES:
                names.append(f["label"])
        observed = [f["order"] for f in found]
        unobserved = []
        for order in range(1, snapshot_count + 1):
            if order in observed:
                continue
            state = coverage[order - 1].get((cid, source))
            unobserved.append(
                {
                    "order": order,
                    "state": {
                        None: "course_not_present",
                        "source_failed": "source_failed",
                        "source_not_requested": "source_not_requested",
                        "read_ok_boundary": "not_found_boundary_evidence",
                        "read_ok_unknown": "not_found_insufficient_evidence",
                    }[state],
                }
            )
        follow = is_numeric_id(rid)
        out.append(
            {
                "kind": "record",
                "course": {"id": cid, "code": codes.get((cid, "code"))},
                "source": source,
                "record_id": rid if follow else _safe(_clean(rid)),
                "label": found[-1]["label"] if found else "(untitled)",
                "names_seen": names,
                "renamed": len({f["label"] for f in found}) > 1,
                "observed_in": observed,
                "matched_in": [f["order"] for f in found if f["matched"]],
                "matched_snapshot_count": sum(1 for f in found if f["matched"]),
                "matched_fields": sorted({w for f in found for w in f["where"]}),
                "ambiguous_in": [f["order"] for f in found if f["count"] > 1],
                "unobserved_in": unobserved,
                "position": None,
                "timeline": {
                    "available": follow,
                    "command": TIMELINE_TEMPLATE.format(course=cid, source=source, id=rid)
                    if follow
                    else None,
                    "reason": None if follow else "record id is not a numeric provider id",
                },
            }
        )
    for hit in grade_hits:
        out.append(
            {
                "kind": "observation",
                "course": {"id": hit["course"], "code": hit["code"]},
                "source": "grades",
                "record_id": None,
                "label": hit["label"],
                "names_seen": [hit["label"]],
                "renamed": False,
                "observed_in": [hit["order"]],
                "matched_in": [hit["order"]],
                "matched_snapshot_count": 1,
                "matched_fields": ["label"],
                "ambiguous_in": [],
                "unobserved_in": [],
                "position": hit["position"],
                "timeline": {
                    "available": False,
                    "command": None,
                    "reason": "grade items have no provider identity and cannot be traced",
                },
            }
        )
    src_order = {s: i for i, s in enumerate(SOURCES)}

    def sort_key(r: dict[str, Any]) -> tuple[Any, ...]:
        rid = r["record_id"] or ""
        return (
            int(r["course"]["id"]),
            src_order[r["source"]],
            len(rid),
            rid,
            r["observed_in"][0] if r["observed_in"] else 0,
            r["position"] or 0,
        )

    return sorted(out, key=sort_key)


# ------------------------------------------------------------------ rendering


def _orders(values: list[int], limit: int = 20) -> str:
    shown = ", ".join(str(v) for v in values[:limit])
    return shown + (f", ... (+{len(values) - limit})" if len(values) > limit else "")


_STATE_TEXT = {
    "course_not_present": "course not in that snapshot",
    "source_failed": "source failed when saved",
    "source_not_requested": "source not requested",
    "not_found_boundary_evidence": "not found (strongest coverage evidence; not proof of deletion)",
    "not_found_insufficient_evidence": "not found (coverage not proven complete)",
}


def render_history_search(payload: dict[str, Any], *, markdown: bool) -> str:
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    out: list[str] = []

    def heading(text: str, level: int) -> None:
        out.append(f"{'#' * level} {text}" if markdown else text)
        if markdown:
            out.append("")

    heading("Academic history search (offline; saved files only)", 1)
    period, flt, s = payload["period"], payload["filters"], payload["summary"]
    out.append(
        f"Snapshots: {payload['snapshot_count']} (oldest {esc(period['oldest_generated_at'])}; "
        f"newest {esc(period['newest_generated_at'])}). "
        f"Sources searched: {', '.join(flt['sources'])}; "
        f"courses: {', '.join(flt['courses']) if flt['courses'] else 'all'}."
    )
    out.append(
        f"Matches: {s['unique_records_matched']} unique record(s) with provider ids in "
        f"{s['matching_observations'] - s['grade_observations_matched']} matching observation(s)"
        + (
            f"; {s['grade_observations_matched']} grade observation(s) (no identity)"
            if "grades" in flt["sources"]
            else ""
        )
        + f". Showing {s['returned_results']}; limit {flt['limit']}."
    )
    out.append(payload["origin_note"])
    out.append(payload["search_note"])
    if payload["grade_note"]:
        out.append(payload["grade_note"])
    out.append("")
    heading("Snapshots", 2)
    for snap in payload["snapshots"]:
        parts = []
        for name, t in snap["coverage"].items():
            parts.append(
                f"{name} ok {t['read_ok']}/failed {t['failed']}/not requested {t['not_requested']}"
                + (
                    f"/unknown completeness {t['unknown_completeness']}"
                    if t["unknown_completeness"]
                    else ""
                )
            )
        absent = (
            f"; courses absent: {', '.join(snap['courses_absent'])}"
            if snap["courses_absent"]
            else ""
        )
        out.append(
            f"- {snap['order']}. {esc(snap['generated_at'])} (input {snap['supplied_position']}): "
            + "; ".join(parts)
            + absent
        )
    out.append("")
    by_course: dict[str, list[dict[str, Any]]] = {}
    for r in payload["results"]:
        by_course.setdefault(r["course"]["id"], []).append(r)
    for cid, items in by_course.items():
        heading(f"Course {esc(cid)} {esc(items[0]['course']['code'])}", 2)
        for r in items:
            label = {
                "assignments": "assignment",
                "grades": "grade item",
                "announcements": "announcement",
            }[r["source"]]
            if r["kind"] == "observation":
                out.append(
                    f"- [{label}] {esc(r['label'])} | snapshot {r['observed_in'][0]}, "
                    "saved position "
                    f"{r['position']} (not an identity; not followed across snapshots)"
                )
                continue
            line = (
                f"- [{label}] {esc(r['label'])} | id {esc(r['record_id'])} | "
                "observed in snapshot(s) "
                f"{_orders(r['observed_in'])}; matched in {_orders(r['matched_in']) or 'none'}"
            )
            if r["matched_fields"] and r["source"] == "announcements":
                line += f" (matched in {' and '.join(r['matched_fields'])})"
            out.append(line)
            if r["renamed"]:
                out.append(
                    "  renamed between captures: " + " -> ".join(esc(n) for n in r["names_seen"])
                )
            if r["ambiguous_in"]:
                out.append(
                    f"  identity appears more than once in snapshot(s) {_orders(r['ambiguous_in'])}"
                )
            if r["unobserved_in"]:
                out.append(
                    "  not observed in: "
                    + "; ".join(
                        f"{u['order']} ({_STATE_TEXT[u['state']]})" for u in r["unobserved_in"][:20]
                    )
                )
            if r["timeline"]["available"]:
                out.append(f"  follow with: {r['timeline']['command']}")
        out.append("")
    if not payload["results"]:
        out.append("No match in the saved files. This does not prove the item never existed.")
    elif s["omitted_by_limit"]:
        out.append(f"{s['omitted_by_limit']} more result(s) omitted by --limit.")
    if payload["has_uncertainty"]:
        out.append("Some snapshots could not establish absence; treat non-matches as unknown.")
    return "\n".join(out).rstrip() + "\n"
