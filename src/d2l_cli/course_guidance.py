"""Actionable wording for course-selection failures.

Pure text over data the CLI already holds: no provider access and no extra request is made to
build a suggestion. Course fields are provider-controlled, so every one is passed through the
caller's terminal sanitizer and bounded.
"""

from __future__ import annotations

from collections.abc import Callable

from d2l_cli.course_resolver import AmbiguousCourseError, CourseResolutionError

MAX_LISTED_MATCHES = 10
_NAME_LIMIT = 60

NUMERIC_ID_HINT = 'find the numeric id with: d2l courses resolve "<course name or code>"'

_GUIDANCE = {
    "course query is invalid": (
        "course query is invalid; use a course id, code or name of up to 200 printable characters"
    ),
    "course not found": (
        "course not found; check the spelling, or run 'd2l courses list' to see your courses"
    ),
    "course is inactive or inaccessible": (
        "course is inactive or inaccessible; only active, accessible courses can be selected "
        "(run 'd2l courses list' to see your courses)"
    ),
}


def _bounded(value: str) -> str:
    return value if len(value) <= _NAME_LIMIT else value[: _NAME_LIMIT - 1].rstrip() + "…"


def course_error_message(exc: CourseResolutionError, clean: Callable[[str], str]) -> str:
    """One stderr line that says what happened and what to do next. Never picks a course."""
    if isinstance(exc, AmbiguousCourseError):
        shown = exc.matches[:MAX_LISTED_MATCHES]
        details = ", ".join(
            f"{clean(c.id)} {clean(c.code)} {_bounded(clean(c.name))} ({clean(c.semester_name)})"
            for c in shown
        )
        more = len(exc.matches) - len(shown)
        tail = f" and {more} more" if more > 0 else ""
        return (
            f"course query is ambiguous: {details}{tail}; "
            "pass the numeric course id, or a more specific code or name"
        )
    return _GUIDANCE.get(str(exc), str(exc))


MAX_COURSES_CEILING = 20


def course_limit_message(selected: int, limit: int) -> str:
    """Explain a too-large course selection. Nothing was read when this is shown."""
    base = f"{selected} courses were selected but --max-courses is {limit}; no course was read. "
    if selected > MAX_COURSES_CEILING:
        return (
            base + f"That is more than the maximum of {MAX_COURSES_CEILING}: narrow the selection "
            "with --course <id, code or name> (repeatable)."
        )
    return (
        base + f"Raise --max-courses (up to {MAX_COURSES_CEILING}; more courses mean more "
        "provider reads), or narrow the selection with --course."
    )
