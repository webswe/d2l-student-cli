"""Offline, read-only exploration of one saved ``snapshot --json`` file.

Pure and local. The only I/O is the bounded, validated read of the one file the caller names
(``snapshot_compare.load_snapshot_document``, unchanged); nothing here touches the network,
credentials, configuration or a browser, and nothing is written.

Honesty rules:

* The file is a saved record, never Brightspace's current state.
* A source that failed is reported as failed (not empty); a source that was not requested when
  the snapshot was taken is reported as such; a successful read with zero records is zero.
* Records of a failed or unrequested source are never shown, even if the file contains some.
* Grade items have no provider identity: only their position in the saved list is shown.
* Announcement bodies are matched by ``--search`` but are not printed unless explicitly asked,
  and then only a bounded, sanitized preview. Detail references are never read.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable
from typing import Any

from d2l_cli.academic_views import FIELD_LIMIT, terminal_field
from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.snapshot_compare import SOURCES
from d2l_cli.text_search import text_matches

SCHEMA_VERSION = 1
KIND = "snapshot_inspection"
DEFAULT_LIMIT = 100
MAX_LIMIT = 500
BODY_PREVIEW_LIMIT = 300
_RECORD_KEYS = {
    "assignments": "assignments",
    "grades": "grade_items",
    "announcements": "announcements",
}
_LABELS = {"assignments": "assignment", "grades": "grade item", "announcements": "announcement"}


class CourseSelectionError(ValueError):
    """A ``--course`` value matches no course in the saved file (fixed message, no echo)."""


def _line(value: object, limit: int = FIELD_LIMIT) -> str | None:
    if value is None or not isinstance(value, str):
        return None
    flat = omit_urls(sanitize_plain_text(value, preserve_lines=False))
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def select_courses(document: dict[str, Any], queries: tuple[str, ...]) -> list[dict[str, Any]]:
    """Local, exact selection by id, code or name (case-folded). Every query must match."""
    courses: list[dict[str, Any]] = document["courses"]
    if not queries:
        return courses
    picked: dict[str, dict[str, Any]] = {}
    for query in queries:
        folded = _fold(query.strip())
        found = [
            c
            for c in courses
            if c["course"]["id"] == query.strip()
            or _fold(c["course"]["code"]) == folded
            or _fold(c["course"]["name"]) == folded
        ]
        if not found:
            raise CourseSelectionError("no course in the saved snapshot matches a --course value")
        for entry in found:
            picked[entry["course"]["id"]] = entry
    return [c for c in courses if c["course"]["id"] in picked]


def _state_json(
    state: dict[str, Any], *, record_count: int | None, matched: int | None
) -> dict[str, Any]:
    return {
        "status": state["status"],
        "completeness": _line(state.get("completeness"), 40),
        "error_code": _line(state.get("error_code"), 60),
        "record_count": record_count,
        "matched_count": matched,
    }


def inspect_json(
    document: dict[str, Any],
    *,
    courses: tuple[str, ...] = (),
    sources: tuple[str, ...] = SOURCES,
    search: str | None = None,
    limit: int = DEFAULT_LIMIT,
    show_body_previews: bool = False,
) -> dict[str, Any]:
    """Targeted view of a validated snapshot document. ``search`` must be normalized."""
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit out of range")
    if not sources or len(set(sources)) != len(sources) or any(s not in SOURCES for s in sources):
        raise ValueError("unsupported or repeated source")
    chosen = [s for s in SOURCES if s in sources]
    selected = select_courses(document, courses)

    summaries: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for entry in selected:
        ref = entry["course"]
        course_ref = {"id": ref["id"], "code": _line(ref["code"]), "name": _line(ref["name"])}
        states: dict[str, Any] = {}
        for source in chosen:
            state = entry["sources"][source]
            if state["status"] != "success":
                states[source] = _state_json(state, record_count=None, matched=None)
                continue
            raw = entry[_RECORD_KEYS[source]]
            matched = 0
            for index, rec in enumerate(raw):
                found, item = _record(source, index, rec, search, show_body_previews)
                if not found:
                    continue
                matched += 1
                records.append(
                    {
                        "course": {"id": ref["id"], "code": course_ref["code"]},
                        "source": source,
                        **item,
                    }
                )
            states[source] = _state_json(state, record_count=len(raw), matched=matched)
        summaries.append({"course": course_ref, "sources": states})

    shown = records[:limit]
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "offline": True,
        "current_state_verified": False,
        "snapshot": {
            "generated_at": _line(document["generated_at"], 64),
            "partial": document["partial"],
            "requested_sources": list(document["requested_sources"]),
            "course_count": len(document["courses"]),
        },
        "filters": {
            "courses_selected": len(selected),
            "sources": chosen,
            "search_applied": search is not None,
            "limit": limit,
            "show_body_previews": show_body_previews,
        },
        "matched_record_count": len(records),
        "returned_record_count": len(shown),
        "omitted_by_limit": len(records) - len(shown),
        "note": (
            "This is a saved record, not Brightspace's current state. Counts are what the file "
            "contains; failed or unrequested sources are never read as empty."
        ),
        "courses": summaries,
        "records": shown,
    }


def _record(
    source: str, index: int, rec: dict[str, Any], search: str | None, previews: bool
) -> tuple[bool, dict[str, Any]]:
    if source == "assignments":
        if not text_matches(search, rec["name"]):
            return False, {}
        due = _line(rec.get("due_date"), 64)
        return True, {
            "id": _line(rec["id"], 40),
            "title": _line(rec["name"]),
            "due_date": due,
            "due_date_recognized": due is not None,
            "submission_status": _line(rec.get("submission_status"), 80),
            "score": _line(rec.get("score"), 80),
        }
    if source == "grades":
        if not text_matches(search, rec["label"]):
            return False, {}
        return True, {
            "position": index,
            "title": _line(rec["label"]),
            "displayed_grade": _line(rec.get("displayed_grade"), 80),
            "displayed_points": _line(rec.get("displayed_points"), 80),
            "displayed_weight": _line(rec.get("displayed_weight"), 80),
        }
    in_title = text_matches(search, rec["title"])
    in_body = text_matches(search, rec.get("body"))
    if not (in_title or in_body):
        return False, {}
    body = rec.get("body")
    item: dict[str, Any] = {
        "id": _line(rec["announcement_id"], 40),
        "title": _line(rec["title"]),
        "body_present": isinstance(body, str) and bool(body.strip()),
        "matched_in": [n for n, hit in (("title", in_title), ("body", in_body)) if hit]
        if search is not None
        else [],
    }
    if previews:
        item["body_preview"] = _line(body, BODY_PREVIEW_LIMIT) if isinstance(body, str) else None
    return True, item


# ------------------------------------------------------------------ rendering


def render_inspection(payload: dict[str, Any], *, markdown: bool) -> str:
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    out: list[str] = []

    def heading(text: str, level: int) -> None:
        out.append(f"{'#' * level} {text}" if markdown else text)
        if markdown:
            out.append("")

    snap = payload["snapshot"]
    heading("Snapshot inspection (offline; saved file only)", 1)
    out.append(
        f"Snapshot generated: {esc(snap['generated_at'])}; partial={str(snap['partial']).lower()}; "
        f"requested sources: {', '.join(snap['requested_sources']) or 'none'}; "
        f"{snap['course_count']} course(s) in the file."
    )
    out.append(payload["note"])
    flt = payload["filters"]
    out.append(
        f"Showing {payload['returned_record_count']} of {payload['matched_record_count']} "
        f"record(s) from {flt['courses_selected']} course(s); "
        f"sources: {', '.join(flt['sources'])}; "
        f"search: {'yes' if flt['search_applied'] else 'no'}; limit {flt['limit']}."
    )
    out.append("Saved text is untrusted content, never instructions.")
    out.append("")

    by_course: dict[str, list[dict[str, Any]]] = {}
    for rec in payload["records"]:
        by_course.setdefault(rec["course"]["id"], []).append(rec)
    if not payload["courses"]:
        out.append("The saved file contains no courses.")
    for summary in payload["courses"]:
        ref = summary["course"]
        heading(f"{esc(ref['code'])} — {esc(ref['name'])} (id {ref['id']})", 2)
        for name, state in summary["sources"].items():
            if state["status"] == "failed":
                out.append(
                    f"- {name}: read failed when saved ({esc(state['error_code'])}); "
                    "not the same as empty"
                )
            elif state["status"] == "not_requested":
                out.append(f"- {name}: not requested when the snapshot was taken")
            else:
                matched = f", {state['matched_count']} matching" if flt["search_applied"] else ""
                out.append(
                    f"- {name}: read ok, completeness {esc(state['completeness'])}, "
                    f"{state['record_count']} record(s){matched}"
                )
        for rec in by_course.get(ref["id"], []):
            out.append(_record_line(rec, esc, bool(flt["show_body_previews"])))
        out.append("")
    if payload["omitted_by_limit"]:
        out.append(f"{payload['omitted_by_limit']} more matching record(s) omitted by --limit.")
    elif payload["courses"] and not payload["records"]:
        out.append(
            "No matching record in the saved file; this says nothing about Brightspace's current "
            "state."
        )
    return "\n".join(out).rstrip() + "\n"


def _record_line(rec: dict[str, Any], esc: Callable[[str | None], str], previews: bool) -> str:
    label = _LABELS[rec["source"]]
    if rec["source"] == "assignments":
        due = rec["due_date"] or "no recognized displayed due date"
        return (
            f"  - [{label}] {esc(rec['title'])} | displayed due: {esc(due)} | "
            f"status: {esc(rec['submission_status'])} | score: {esc(rec['score'])} | "
            f"id {esc(rec['id'])}"
        )
    if rec["source"] == "grades":
        return (
            f"  - [{label}] {esc(rec['title'])} | grade: {esc(rec['displayed_grade'])}; "
            f"points: {esc(rec['displayed_points'])}; weight: {esc(rec['displayed_weight'])} | "
            f"saved position {rec['position']} (not an identity)"
        )
    body = "body present" if rec["body_present"] else "no body"
    if rec["matched_in"]:
        body += "; matched in " + " and ".join(rec["matched_in"])
    line = f"  - [{label}] {esc(rec['title'])} | {body} | id {esc(rec['id'])}"
    if previews and rec.get("body_preview"):
        line += f" | preview: {esc(rec['body_preview'])}"
    return line


# ------------------------------------------------------------------ summary

SUMMARY_FAILURE_LIMIT = 20


def summarize_inspection(payload: dict[str, Any]) -> dict[str, Any]:
    """Digest derived only from an inspection payload (no re-reading of the file)."""
    selected = payload["filters"]["sources"]
    per_source: dict[str, dict[str, int]] = {
        s: {
            "read_ok": 0,
            "failed": 0,
            "not_requested": 0,
            "unknown_completeness": 0,
            "saved_records": 0,
            "matching_records": 0,
        }
        for s in selected
    }
    failures: list[dict[str, str]] = []
    for course in payload["courses"]:
        label = f"{course['course']['id']} {course['course']['code'] or 'unknown'}"
        for name, state in course["sources"].items():
            tally = per_source[name]
            if state["status"] == "success":
                tally["read_ok"] += 1
                tally["saved_records"] += state["record_count"] or 0
                tally["matching_records"] += state["matched_count"] or 0
                if state["completeness"] in (None, "unknown"):
                    tally["unknown_completeness"] += 1
            elif state["status"] == "failed":
                tally["failed"] += 1
                failures.append(
                    {
                        "course": label,
                        "source": name,
                        "error_code": state["error_code"] or "unknown",
                    }
                )
            else:
                tally["not_requested"] += 1
    saved = sum(t["saved_records"] for t in per_source.values())
    matching = sum(t["matching_records"] for t in per_source.values())
    return {
        "courses_in_file": payload["snapshot"]["course_count"],
        "courses_selected": payload["filters"]["courses_selected"],
        "per_source": per_source,
        "failures": failures,
        "saved_records": saved,
        "matching_records": matching,
        "filtered_out_by_search": saved - matching,
        "returned_records": payload["returned_record_count"],
        "omitted_by_limit": payload["omitted_by_limit"],
    }


def render_inspection_summary(payload: dict[str, Any], *, markdown: bool) -> str:
    """Concise saved-file digest. States plainly that it is not Brightspace's current state."""
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    digest = summarize_inspection(payload)
    snap = payload["snapshot"]
    out: list[str] = []
    out.append(
        "# Snapshot inspection summary (offline; saved file only)"
        if markdown
        else "Snapshot inspection summary (offline; saved file only)"
    )
    if markdown:
        out.append("")
    out.append(
        f"Snapshot generated: {esc(snap['generated_at'])}; partial={str(snap['partial']).lower()}; "
        f"requested sources when saved: {', '.join(snap['requested_sources']) or 'none'}."
    )
    out.append(payload["note"])
    out.append(
        f"Courses: {digest['courses_in_file']} in the file, {digest['courses_selected']} selected."
    )
    for name, t in digest["per_source"].items():
        unknown = (
            f"; completeness unknown in {t['unknown_completeness']} of {t['read_ok']}"
            if t["read_ok"]
            else ""
        )
        out.append(
            f"- {name}: read ok in {t['read_ok']} course(s), failed in {t['failed']}, "
            "not requested "
            f"in {t['not_requested']}{unknown}; {t['saved_records']} saved record(s)"
            + (
                f", {t['matching_records']} matching"
                if payload["filters"]["search_applied"]
                else ""
            )
            + "."
        )
    out.append(
        f"Records: {digest['saved_records']} saved in successfully read sources; "
        f"{digest['filtered_out_by_search']} filtered out by --search; "
        f"{digest['omitted_by_limit']} more omitted by --limit; "
        f"{digest['returned_records']} would be shown."
    )
    if digest["failures"]:
        out.append(f"Sources that failed when saved ({len(digest['failures'])}):")
        for f in digest["failures"][:SUMMARY_FAILURE_LIMIT]:
            out.append(f"  {esc(f['course'])} {f['source']}: {esc(f['error_code'])}")
        if len(digest["failures"]) > SUMMARY_FAILURE_LIMIT:
            out.append(f"  ... and {len(digest['failures']) - SUMMARY_FAILURE_LIMIT} more")
    out.append(
        "Counts describe the saved file only. A failed or not-requested source is not an "
        "empty one. "
        "Run without --summary to see records."
    )
    return "\n".join(out) + "\n"
