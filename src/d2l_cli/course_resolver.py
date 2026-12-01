"""Deterministic resolution of visible courses from one complete course listing."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

from d2l_cli.course_service import CourseService
from d2l_cli.models.course import Course


class CourseResolutionError(ValueError):
    """A query has no safe, unique accessible course result."""


class AmbiguousCourseError(CourseResolutionError):
    def __init__(self, matches: tuple[Course, ...]) -> None:
        super().__init__("course query is ambiguous")
        self.matches = matches


def _key(value: str) -> str:
    return "".join(char for char in value.casefold() if char.isalnum())


def validate_course_query(query: str) -> str:
    """Validate and normalize a course query without any provider data."""
    if not isinstance(query, str) or len(query) > 200 or not query.strip():
        raise CourseResolutionError("course query is invalid")

    # Format controls can change what a person sees; pictographic symbols must
    # not disappear and accidentally turn a hostile query into a valid code.
    if any(
        (unicodedata.category(char).startswith("C") and char != "	")
        or unicodedata.category(char) == "So"
        or (char.isspace() and char not in " 	")
        for char in query
    ):
        raise CourseResolutionError("course query is invalid")

    query = query.strip()
    if not _key(query):
        raise CourseResolutionError("course query is invalid")
    return query


MATCH_BY_ID = "course id"
_STAGE_LABELS = (
    "exact course code",
    "exact course name",
    "unique prefix of a course code or name",
    "unique substring of a course code or name",
)


def resolve_course(query: str, courses: list[Course]) -> Course:
    """Resolve by ID, code, name, prefix, then substring; never pick a tie."""
    return resolve_course_explained(query, courses)[0]


def resolve_course_explained(query: str, courses: list[Course]) -> tuple[Course, str]:
    """Like :func:`resolve_course`, also naming the rule that matched (for display only).

    The precedence and the refusal to pick among ties are exactly those of ``resolve_course``.
    """
    query = validate_course_query(query)
    key = _key(query)

    visible = [course for course in courses if course.is_active and course.can_access]

    if query.isascii() and query.isdecimal():
        numeric_matches = [course for course in courses if course.id == query]
        if not numeric_matches:
            raise CourseResolutionError("course not found")
        if len(numeric_matches) != 1 or numeric_matches[0] not in visible:
            raise CourseResolutionError("course is inactive or inaccessible")
        return numeric_matches[0], MATCH_BY_ID

    stages: tuple[Callable[[Course], bool], ...] = (
        lambda c: _key(c.code) == key,
        lambda c: _key(c.name) == key,
        lambda c: _key(c.code).startswith(key) or _key(c.name).startswith(key),
        lambda c: key in _key(c.code) or key in _key(c.name),
    )

    for label, matches_stage in zip(_STAGE_LABELS, stages, strict=True):
        matches = tuple(course for course in visible if matches_stage(course))
        if len(matches) == 1:
            return matches[0], label
        if len(matches) > 1:
            raise AmbiguousCourseError(matches)

    raise CourseResolutionError("course not found")


class CourseResolver:
    def __init__(self, service: CourseService) -> None:
        self._service = service

    def resolve(self, query: str) -> Course:
        return resolve_course(query, self._service.list_courses())

    def resolve_explained(self, query: str) -> tuple[Course, str]:
        return resolve_course_explained(query, self._service.list_courses())
