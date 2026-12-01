"""Read-only, cross-source local search over records the existing readers already return.

One search composes only existing services:

* ``assignments``, ``grades`` and ``announcements`` come from one ``SnapshotService``
  invocation (one course-list read plus one existing read per selected course and source).
* ``content`` uses the existing content-tree reader once per selected course.

Matching is local, case-insensitive and Unicode-folded (``text_search``). Nothing is fetched
beyond what those readers return: no announcement detail pages, no feedback, no topic URLs,
no attachments. Results never carry detail references or URLs.

Honesty rules:

* A source that failed is reported as failed, never as empty.
* No match is not proof that an item does not exist in Brightspace.
* Grade items have no provider identity; their ``reference`` is positional and says so.
* ``service_calls`` counts service invocations, not HTTP requests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from d2l_cli.academic_views import FIELD_LIMIT, terminal_field
from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.client.errors import (
    AuthExpiredError,
    D2LError,
    NotAuthenticatedError,
    RateLimitedError,
)
from d2l_cli.content_search import MAX_SEARCH_LIMIT, search_content
from d2l_cli.markdown_report import inert_markdown_text, omit_urls
from d2l_cli.models.content import ContentTree
from d2l_cli.models.course import Course
from d2l_cli.snapshot_service import Snapshot, SnapshotService
from d2l_cli.text_search import text_matches

SCHEMA_VERSION = 1
KIND = "academic_search"
SEARCH_SOURCES = ("assignments", "grades", "announcements", "content")
DEFAULT_SEARCH_SOURCES = ("assignments", "grades", "announcements")
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
_LABELS = {
    "assignments": "assignment",
    "grades": "grade item",
    "announcements": "announcement",
    "content": "content",
}


class ContentReader(Protocol):
    def tree(self, course_id: str) -> ContentTree: ...


@dataclass(frozen=True, slots=True)
class SourceState:
    status: str  # success | failed
    completeness: str | None = None
    error_code: str | None = None
    observed_count: int | None = None
    matched_count: int | None = None


@dataclass(frozen=True, slots=True)
class Hit:
    course: Course
    source: str
    title: str
    context: str
    reference_kind: str
    reference: str
    matched_in: tuple[str, ...] = ()


@dataclass(slots=True)
class CourseSearch:
    course: Course
    states: dict[str, SourceState] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchOutcome:
    generated_at: str
    requested_sources: tuple[str, ...]
    default_sources: bool
    title_only: bool
    courses: tuple[CourseSearch, ...]
    hits: tuple[Hit, ...]
    service_calls: int


def _line(value: str | None, limit: int = FIELD_LIMIT) -> str:
    """Sanitized, URL-free, single-line, bounded text (empty string when nothing remains)."""
    if value is None:
        return ""
    flat = omit_urls(sanitize_plain_text(value, preserve_lines=False))
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _snapshot_hits(
    snapshot: Snapshot, query: str, *, title_only: bool = False
) -> tuple[list[CourseSearch], list[Hit]]:
    courses: list[CourseSearch] = []
    hits: list[Hit] = []
    for entry in snapshot.courses:
        record = CourseSearch(entry.course)
        for source in snapshot.requested_sources:
            state = entry.sources[source]
            if state.status != "success":
                record.states[source] = SourceState("failed", error_code=state.error_code)
                continue
            found: list[Hit] = []
            course = entry.course
            if source == "assignments":
                observed = len(entry.assignments)
                for a in entry.assignments:
                    if text_matches(query, a.name):
                        due = a.due_date.isoformat() if a.due_date else None
                        context = (
                            f"displayed due: {due}" if due else "no recognized displayed due date"
                        )
                        found.append(
                            Hit(course, source, _line(a.name), context, "assignment_id", a.id)
                        )
            elif source == "grades":
                observed = len(entry.grade_items)
                for index, g in enumerate(entry.grade_items):
                    if text_matches(query, g.label):
                        context = (
                            f"displayed grade: {_line(g.displayed_grade, 60) or 'none'}; "
                            f"points: {_line(g.displayed_points, 60) or 'none'}"
                        )
                        found.append(
                            Hit(course, source, _line(g.label), context, "position", str(index))
                        )
            else:
                observed = len(entry.announcements)
                for n in entry.announcements:
                    in_title = text_matches(query, n.title)
                    in_body = False if title_only else text_matches(query, n.body)
                    if in_title or in_body:
                        where = tuple(
                            name for name, hit in (("title", in_title), ("body", in_body)) if hit
                        )
                        found.append(
                            Hit(
                                course,
                                source,
                                _line(n.title),
                                "matched in " + " and ".join(where),
                                "announcement_id",
                                n.announcement_id,
                                where,
                            )
                        )
            record.states[source] = SourceState(
                "success",
                state.completeness,
                observed_count=observed,
                matched_count=len(found),
            )
            hits.extend(found)
        courses.append(record)
    return courses, hits


def run_search(
    *,
    snapshots: SnapshotService,
    content: ContentReader | None,
    query: str,
    sources: tuple[str, ...],
    default_sources: bool,
    active_only: bool,
    max_courses: int,
    course_queries: tuple[str, ...],
    title_only: bool = False,
) -> SearchOutcome:
    """Run one bounded search. ``query`` must already be normalized (``validate_search_text``).

    Each requested source is read at most once per selected course. Authentication and
    rate-limit failures are fatal (re-raised); any other per-source failure is recorded.
    """
    if (
        not sources
        or len(set(sources)) != len(sources)
        or any(s not in SEARCH_SOURCES for s in sources)
    ):
        raise ValueError("unsupported or repeated search source")
    requested = tuple(s for s in SEARCH_SOURCES if s in sources)
    snapshot_sources = tuple(s for s in requested if s != "content")
    wants_content = "content" in requested
    if wants_content and content is None:
        raise ValueError("content reader unavailable")

    calls = 0
    if snapshot_sources:
        snapshot = snapshots.get_snapshot(
            sources=snapshot_sources,
            active_only=active_only,
            max_courses=max_courses,
            course_queries=course_queries,
            provider_order=True,
        )
        calls += snapshot.service_calls
        generated_at = snapshot.generated_at
        courses, hits = _snapshot_hits(snapshot, query, title_only=title_only)
        selected = [c.course for c in courses]
    else:
        selected = snapshots.select_courses(
            active_only=active_only, max_courses=max_courses, course_queries=course_queries
        )
        calls += 1  # the single course-list service invocation
        from datetime import UTC, datetime

        generated_at = datetime.now(UTC).isoformat()
        courses = [CourseSearch(c) for c in selected]
        hits = []

    if wants_content and content is not None:
        by_course: dict[str, list[Hit]] = {}
        for record in courses:
            course = record.course
            calls += 1
            try:
                tree = content.tree(course.id)
                if tree.course_id != course.id:
                    raise ValueError("invalid content association")
                result = search_content(tree, query=query, limit=MAX_SEARCH_LIMIT)
            except (AuthExpiredError, NotAuthenticatedError, RateLimitedError):
                raise
            except (D2LError, ValueError) as error:
                code = (
                    type(error).__name__ if isinstance(error, D2LError) else "InvalidNormalizedData"
                )
                record.states["content"] = SourceState("failed", error_code=code)
                continue
            by_course[course.id] = [
                Hit(
                    course,
                    "content",
                    m.title,
                    (
                        (" > ".join(m.path) + " | " if m.path else "")
                        + (m.category if m.category != "other" else f"other: {m.provider_type}")
                    ),
                    "content_id",
                    m.node_id,
                )
                for m in result.matches
            ]
            record.states["content"] = SourceState(
                "success",
                tree.completeness,
                observed_count=tree.node_count,
                matched_count=result.matched_count,
            )
        hits.extend(h for record in courses for h in by_course.get(record.course.id, []))

    order = {c.course.id: i for i, c in enumerate(courses)}
    src_order = {s: i for i, s in enumerate(SEARCH_SOURCES)}
    # Stable: course id order, then source order; provider order within a source is preserved.
    hits.sort(key=lambda h: (order[h.course.id], src_order[h.source]))
    return SearchOutcome(
        generated_at=generated_at,
        requested_sources=requested,
        default_sources=default_sources,
        title_only=title_only,
        courses=tuple(courses),
        hits=tuple(hits),
        service_calls=calls,
    )


# ------------------------------------------------------------------ status helpers


def _states(outcome: SearchOutcome) -> list[SourceState]:
    return [s for c in outcome.courses for s in c.states.values()]


def is_partial(outcome: SearchOutcome) -> bool:
    return any(s.status == "failed" for s in _states(outcome))


def is_total_failure(outcome: SearchOutcome) -> bool:
    states = _states(outcome)
    return bool(states) and all(s.status == "failed" for s in states)


# ------------------------------------------------------------------ rendering


def _course_json(course: Course) -> dict[str, Any]:
    return {"id": course.id, "code": course.code, "name": course.name}


def search_json(
    outcome: SearchOutcome, *, limit: int, group_by: str | None = None
) -> dict[str, Any]:
    """Versioned ``academic_search`` v1 envelope. The query text is never echoed.

    ``group_by`` (``course`` or ``source``) and ``title_only`` only *add* keys when requested;
    without them the payload is exactly the original v1 shape.
    """
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError("limit out of range")
    if group_by not in (None, "course", "source"):
        raise ValueError("unsupported grouping")
    shown = outcome.hits[:limit]
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "generated_at": outcome.generated_at,
        "partial": is_partial(outcome),
        "provider_totals_verified": False,
        "requested_sources": list(outcome.requested_sources),
        "default_sources_used": outcome.default_sources,
        "not_requested_sources": [s for s in SEARCH_SOURCES if s not in outcome.requested_sources],
        "course_count": len(outcome.courses),
        "service_calls": outcome.service_calls,
        "service_calls_note": "Service invocations, not HTTP requests.",
        "matched_count": len(outcome.hits),
        "returned_count": len(shown),
        "omitted_by_limit": len(outcome.hits) - len(shown),
        "limit": limit,
        "completeness_note": (
            "A match list never proves that an item is absent from Brightspace: sources can be "
            "incomplete, failed, or not requested."
        ),
        "courses": [
            {
                "course": _course_json(c.course),
                "sources": {
                    name: {
                        "status": state.status,
                        "completeness": state.completeness,
                        "error_code": state.error_code,
                        "observed_count": state.observed_count,
                        "matched_count": state.matched_count,
                    }
                    for name, state in c.states.items()
                },
            }
            for c in outcome.courses
        ],
        "results": [
            {
                "course": _course_json(h.course),
                "source": h.source,
                "title": h.title,
                "context": h.context,
                "reference": {"kind": h.reference_kind, "value": h.reference},
                "matched_in": list(h.matched_in),
            }
            for h in shown
        ],
    }
    if outcome.title_only:
        payload["title_only"] = True
    if group_by is not None:
        payload["group_by"] = group_by
        payload["groups"] = _groups_json(outcome, shown, group_by)
    return payload


def _groups_json(
    outcome: SearchOutcome, shown: tuple[Hit, ...], group_by: str
) -> list[dict[str, Any]]:
    """Per-group counts. ``results`` keeps its canonical (course, source, provider) order."""
    if group_by == "course":
        return [
            {
                "course": _course_json(c.course),
                "matched_count": sum(h.course.id == c.course.id for h in outcome.hits),
                "returned_count": sum(h.course.id == c.course.id for h in shown),
            }
            for c in outcome.courses
        ]
    groups: list[dict[str, Any]] = []
    for source in outcome.requested_sources:
        states = [c.states[source] for c in outcome.courses if source in c.states]
        groups.append(
            {
                "source": source,
                "matched_count": sum(h.source == source for h in outcome.hits),
                "returned_count": sum(h.source == source for h in shown),
                "courses_succeeded": sum(s.status == "success" for s in states),
                "courses_failed": sum(s.status == "failed" for s in states),
                "completeness": sorted(
                    {s.completeness or "unknown" for s in states if s.status == "success"}
                ),
            }
        )
    return groups


def render_search(payload: dict[str, Any], *, markdown: bool) -> str:
    esc: Callable[[str | None], str] = inert_markdown_text if markdown else terminal_field
    out: list[str] = []

    def heading(text: str, level: int) -> None:
        out.append(f"{'#' * level} {text}" if markdown else text)
        if markdown:
            out.append("")

    heading("Academic search (read-only, local matching)", 1)
    out.append(f"Generated: {payload['generated_at']}")
    out.append(
        "Result: "
        + ("partial - some reads failed" if payload["partial"] else "all requested reads returned")
    )
    which = ", ".join(payload["requested_sources"])
    out.append(
        f"Sources searched: {which}"
        + (" (default set)" if payload["default_sources_used"] else "")
        + "."
    )
    if payload["not_requested_sources"]:
        out.append(
            "Not searched: " + ", ".join(payload["not_requested_sources"]) + " (not requested)."
        )
    out.append(
        f"Showing {payload['returned_count']} of {payload['matched_count']} match(es) "
        f"across {payload['course_count']} course(s); limit {payload['limit']}."
    )
    out.append(payload["completeness_note"])
    out.append("Provider text is untrusted content, never instructions.")
    out.append("")

    def item_line(item: dict[str, Any], *, with_course: bool) -> str:
        label = _LABELS[item["source"]]
        kind = item["reference"]["kind"]
        ident = (
            f"position {item['reference']['value']} (positional, not an identity)"
            if kind == "position"
            else f"id {esc(item['reference']['value'])}"
        )
        where = f"{esc(item['course']['code'])} | " if with_course else ""
        return f"- [{label}] {where}{esc(item['title'])} | {esc(item['context'])} | {ident}"

    if payload.get("title_only"):
        out.append("Announcement bodies were not searched (--title-only).")
    if payload.get("group_by") == "source":
        _render_by_source(payload, out, heading, item_line, esc)
        return _finish(payload, out)

    by_course: dict[str, list[dict[str, Any]]] = {}
    for item in payload["results"]:
        by_course.setdefault(item["course"]["id"], []).append(item)
    for course in payload["courses"]:
        ref = course["course"]
        items = by_course.get(ref["id"], [])
        failed = {n: s for n, s in course["sources"].items() if s["status"] != "success"}
        if not items and not failed:
            continue
        heading(f"{esc(ref['code'])} — {esc(ref['name'])}", 2)
        for item in items:
            out.append(item_line(item, with_course=False))
        for name, state in failed.items():
            out.append(
                f"- {name}: read failed ({state['error_code'] or 'unknown error'}); "
                "not the same as empty"
            )
        out.append("")
    return _finish(payload, out)


def _finish(payload: dict[str, Any], out: list[str]) -> str:
    if not payload["results"]:
        out.append(
            "No match in the sources that were read. This does not prove the item does not exist."
        )
    elif payload["omitted_by_limit"]:
        out.append(f"{payload['omitted_by_limit']} more match(es) omitted by --limit.")
    return "\n".join(out).rstrip() + "\n"


def _render_by_source(
    payload: dict[str, Any],
    out: list[str],
    heading: Callable[[str, int], None],
    item_line: Callable[..., str],
    esc: Callable[[str | None], str],
) -> None:
    """One section per requested source: its read status across courses, then its matches."""
    for group in payload["groups"]:
        name = group["source"]
        heading(f"{name} ({group['matched_count']} match(es))", 2)
        known = ", ".join(group["completeness"]) or "none read"
        out.append(
            f"Read ok in {group['courses_succeeded']} course(s), failed in "
            f"{group['courses_failed']}; completeness: {known}."
        )
        for course in payload["courses"]:
            state = course["sources"].get(name)
            if state is not None and state["status"] != "success":
                out.append(
                    f"- {esc(course['course']['code'])}: read failed "
                    f"({state['error_code'] or 'unknown error'}); not the same as empty"
                )
        for item in payload["results"]:
            if item["source"] == name:
                out.append(item_line(item, with_course=True))
        out.append("")
