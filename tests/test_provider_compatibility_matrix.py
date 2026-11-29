"""Synthetic provider compatibility matrix.

These are FICTIONAL payload mutations. They show how the parsers behave when a
tenant returns an unexpected shape; they are not evidence about any real
Brightspace deployment and do not change a feature's evidence class.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from provider_fuzz import violations

from d2l_cli.providers import brightspace_calendar as cal
from d2l_cli.providers import brightspace_content as content
from d2l_cli.providers import brightspace_courses as courses
from d2l_cli.providers import brightspace_discussions as disc
from d2l_cli.providers import brightspace_quizzes as quiz

COURSE = "620000"


def calendar_event(event_id: int = 1, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "CalendarEventId": event_id,
        "OrgUnitId": int(COURSE),
        "Title": f"Event {event_id}",
        "Description": "About it",
        "StartDateTime": "2026-03-10T14:00:00.000Z",
        "EndDateTime": "2026-03-10T15:00:00.000Z",
        "StartDay": None,
        "EndDay": None,
        "IsAllDayEvent": False,
        "IsRecurring": False,
        "AssociatedEntity": {"AssociatedEntityType": "D2L.LE.Dropbox", "AssociatedEntityId": 3},
    }
    body.update(extra)
    return body


def page(*items: Any) -> dict[str, Any]:
    return {"Next": None, "Objects": list(items)}


def quiz_node(quiz_id: int = 4401) -> dict[str, Any]:
    return {
        "QuizId": quiz_id,
        "Name": f"Quiz {quiz_id}",
        "IsActive": True,
        "StartDate": "2026-03-01T14:00:00.000Z",
        "EndDate": "2026-03-20T04:59:00.000Z",
        "DueDate": "2026-03-15T04:59:00.000Z",
        "Description": {"Text": {"Text": "Chapter 3", "Html": "<p>x</p>"}, "IsDisplayed": True},
        "SubmissionTimeLimit": {"IsEnforced": True, "ShowClock": True, "TimeLimitValue": 45},
        "AttemptsAllowed": {"IsUnlimited": False, "NumberOfAttemptsAllowed": 2},
    }


def attempt_node(attempt_id: int = 1) -> dict[str, Any]:
    return {
        "AttemptId": attempt_id,
        "QuizId": 4401,
        "UserId": 9001,
        "AttemptNumber": attempt_id,
        "Started": "2026-03-10T15:00:00.000Z",
        "Completed": "2026-03-10T15:30:00.000Z",
        "Score": 8.5,
        "IsPublished": True,
    }


def forum_node() -> dict[str, Any]:
    return {
        "ForumId": 11,
        "OrgUnitId": int(COURSE),
        "Name": "General",
        "Description": {"Text": "d", "Html": "<p>d</p>"},
        "StartDate": None,
        "EndDate": None,
        "IsHidden": False,
        "IsLocked": False,
    }


def post_node() -> dict[str, Any]:
    return {
        "ForumId": 11,
        "TopicId": 22,
        "PostId": 1,
        "ThreadId": 1,
        "ParentPostId": None,
        "PostingUserId": 7777,
        "PostingUserDisplayName": "Alex Fictional",
        "IsAnonymous": False,
        "Subject": "Subject",
        "Message": {"Text": "t", "Html": "<p>t</p>"},
        "DatePosted": "2026-03-10T15:00:00.000Z",
        "LastEditedDate": None,
        "IsDeleted": False,
        "RequiresApproval": False,
        "ReplyPostIds": [],
    }


def module(mid: int, title: str, topics: list[Any] | None = None, modules: list[Any] | None = None):
    return {
        "ModuleId": mid,
        "Title": title,
        "Topics": topics or [],
        "Modules": modules or [],
    }


def topic(tid: int) -> dict[str, Any]:
    return {"TopicId": tid, "Title": "Reading", "TypeIdentifier": "File"}


VERSIONS = [{"ProductCode": "le", "SupportedVersions": ["1.74", "1.82", "1.90"]}]

TARGETS: dict[str, tuple[Any, Any]] = {
    "calendar.parse_events": (
        lambda p: cal.parse_events(p, course_id=COURSE),
        page(calendar_event(1), calendar_event(2)),
    ),
    "calendar.parse_occurrence_events": (
        lambda p: cal.parse_occurrence_events(p, course_id=COURSE),
        page(
            {
                "EventDataInfo": calendar_event(1, IsRecurring=True),
                "Occurrences": [
                    {
                        "RecurrenceId": 9,
                        "CalendarEventId": 1,
                        "StartDateTime": "2026-03-10T14:00:00.000Z",
                        "EndDateTime": "2026-03-10T15:00:00.000Z",
                        "StartDay": None,
                        "EndDay": None,
                        "IsAllDayEvent": False,
                    }
                ],
            },
        ),
    ),
    "quizzes.parse_quizzes": (
        lambda p: quiz.parse_quizzes(p, course_id=COURSE),
        page(quiz_node(4401), quiz_node(4402)),
    ),
    "quizzes.parse_attempts": (
        lambda p: quiz.parse_attempts(p, course_id=COURSE, quiz_id="4401", user_id="9001"),
        page(attempt_node(1), attempt_node(2)),
    ),
    "discussions.parse_forums": (
        lambda p: disc.parse_forums(p, course_id=COURSE),
        page(forum_node()),
    ),
    "discussions.parse_topics": (
        lambda p: disc.parse_topics(p, course_id=COURSE, forum_id="11"),
        page(
            {
                "TopicId": 22,
                "ForumId": 11,
                "Name": "Topic",
                "Description": {"Text": "d", "Html": "<p>d</p>"},
                "IsHidden": False,
                "IsLocked": False,
            }
        ),
    ),
    "discussions.parse_post_page": (
        lambda p: disc.parse_post_page(p, course_id=COURSE, forum_id="11", topic_id="22"),
        page(post_node()),
    ),
    "content.parse_content_tree": (
        lambda p: content.parse_content_tree(p, course_id=COURSE),
        {"Modules": [module(1, "Week 1", [topic(10)], [module(2, "Sub", [topic(11)])])]},
    ),
    "content.parse_toc": (
        lambda p: content.parse_toc(p, course_id=COURSE),
        {"Modules": [module(1, "Week 1", [topic(10)], [module(2, "Sub", [topic(11)])])]},
    ),
    "content.select_version": (content.select_version, VERSIONS),
    "content.select_file_version": (content.select_file_version, VERSIONS),
}


@pytest.mark.parametrize("name", sorted(TARGETS))
def test_parser_contract_survives_hostile_shapes(name: str) -> None:
    parse, payload = TARGETS[name]
    parse(payload)  # the baseline fictional payload must itself be valid
    assert violations(parse, payload) == []


def _course_node() -> dict[str, Any]:
    return {
        "OrgUnitId": 620000,
        "Code": "FICT101",
        "Name": "Fictional Studies",
        "SemesterName": "Fall",
        "IsActive": True,
        "CanAccessCourse": True,
        "IsNewEnrollment": False,
        "StartDate": None,
        "EndDate": None,
    }


def test_course_entry_contract_survives_hostile_shapes() -> None:
    parse = courses._parse_course
    parse(_course_node())
    assert violations(parse, _course_node()) == []


def test_fuzz_harness_detects_unhandled_exceptions_and_leaked_text() -> None:
    """Guard against a vacuous matrix: a weak parser must be flagged."""
    from d2l_cli.client.errors import ProviderEndpointChangedError

    def weak(payload: Any) -> int:
        return payload["count"] + 1  # TypeError / KeyError on hostile shapes

    assert violations(weak, {"count": 1})

    def leaky(payload: Any) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("name"), str):
            raise ProviderEndpointChangedError(f"bad payload: {payload!r}")

    assert any("hostile text copied" in p for p in violations(leaky, {"name": "ok"}))

    from provider_fuzz import mutants

    assert sum(1 for _ in mutants(TARGETS["quizzes.parse_quizzes"][1])) > 1000


# ------------------------------------------------------------ HTML-backed parsers

import re  # noqa: E402

from provider_fuzz import SENTINEL  # noqa: E402

from d2l_cli.client.errors import D2LError  # noqa: E402
from d2l_cli.providers.brightspace_announcements import parse_announcement_list_html  # noqa: E402
from d2l_cli.providers.brightspace_assignments import parse_assignment_list_page  # noqa: E402
from d2l_cli.providers.brightspace_grades import parse_grade_list_html  # noqa: E402

ASSIGNMENTS_HTML = f"""
<html><body><d2l-table-wrapper><table>
<tr><th>Assignment</th><th>Status</th><th>Score</th><th>&nbsp;</th></tr>
<tr><td><a href="/d2l/lms/dropbox/user/folder_submit_files.d2l?db=90210&amp;ou={COURSE}">
  {SENTINEL} one</a></td><td>Submitted</td><td>18 / 20</td><td></td></tr>
<tr><td><a href="/d2l/lms/dropbox/user/folder_submit_files.d2l?db=90211&amp;ou={COURSE}">
  Homework 2</a></td><td>Not Submitted</td><td></td><td></td></tr>
<tr><td colspan="4">-- Group: Week 3 --</td></tr>
</table></d2l-table-wrapper></body></html>
"""

GRADES_HTML = f"""
<d2l-table-wrapper><table>
<tr><th colspan="2">Grade Item</th><th>Points</th><th>Weight</th><th>Grade</th>
<th>Feedback</th></tr>
<tr><th colspan="2">Group</th><td></td><td>4 / 5</td><td>80%</td><td></td></tr>
<tr><td><d2l-indent></d2l-indent></td><th>{SENTINEL} Lab</th><td>8 / 10</td><td>2 / 3</td>
<td>80%</td><td><a href="/x">View feedback</a></td></tr>
</table></d2l-table-wrapper>
"""

ANNOUNCEMENTS_HTML = f"""
<html><body><form method="POST" action="main.d2l?ou={COURSE}"><table>
<tr><td colspan="2">controls</td></tr>
<tr><th><a href="/d2l/le/news/{COURSE}/501/view?ou={COURSE}">{SENTINEL} title</a></th>
<td>date</td></tr>
<tr><td colspan="2"><d2l-html-block html="&lt;p&gt;Body&lt;/p&gt;"></d2l-html-block></td></tr>
</table></form></body></html>
"""

HTML_TARGETS = {
    "assignments": (lambda h: parse_assignment_list_page(h, course_id=COURSE), ASSIGNMENTS_HTML),
    "grades": (lambda h: parse_grade_list_html(h, course_id=COURSE), GRADES_HTML),
    "announcements": (
        lambda h: parse_announcement_list_html(h, course_id=COURSE),
        ANNOUNCEMENTS_HTML,
    ),
}


def html_variants(html: str) -> list[tuple[str, str]]:
    variants: list[tuple[str, str]] = [("empty", ""), ("text-only", "not html at all")]
    variants += [(f"truncate@{i}", html[:i]) for i in range(0, len(html), 3)]
    tags = list(re.finditer(r"<[^>]+>", html))
    for n, m in enumerate(tags):
        variants.append((f"drop-tag{n}", html[: m.start()] + html[m.end() :]))
        variants.append((f"dup-tag{n}", html[: m.end()] + m.group(0) + html[m.end() :]))
        variants.append(
            (f"hostile-attr{n}", html[: m.end() - 1] + ' x="' + "y" * 5000 + '">' + html[m.end() :])
        )
    variants.append(("deep-nesting", "<div>" * 20_000 + html + "</div>" * 20_000))
    variants.append(("huge-text", html.replace("title", "t" * 300_000)))
    variants.append(("nul-and-controls", html.replace("<td>", "<td>\x00\x1b[31m")))
    variants.append(("unclosed", html.replace("</table>", "")))
    variants.append(("repeated", html * 50))
    return variants


@pytest.mark.parametrize("name", sorted(HTML_TARGETS))
def test_html_parsers_only_raise_typed_errors_and_never_echo_page_text(name: str) -> None:
    parse, html = HTML_TARGETS[name]
    parse(html)  # the baseline fictional page is valid
    problems: list[str] = []
    for label, variant in html_variants(html):
        try:
            parse(variant)
        except D2LError as error:
            if SENTINEL in str(error) or len(str(error)) > 500:
                problems.append(f"{label}: text leaked or unbounded in {type(error).__name__}")
        except RecursionError:
            problems.append(f"{label}: RecursionError")
        except Exception as error:  # noqa: BLE001
            problems.append(f"{label}: {type(error).__name__}")
    assert problems == []


# ------------------------------------------------- targeted known-failure surfaces
# One fictional case per surface the brief names. These document how the parsers
# behave; they are synthetic compatibility, not live provider evidence.

from d2l_cli.client.errors import ProviderEndpointChangedError  # noqa: E402

LISTINGS: dict[str, tuple[Any, Callable[[int], Any], int]] = {
    # name -> (parse(payload), item factory, per-listing item limit)
    "calendar events": (
        lambda p: cal.parse_events(p, course_id=COURSE),
        lambda n: calendar_event(n),
        cal.MAX_EVENTS_PER_COURSE,
    ),
    "quizzes": (
        lambda p: quiz.parse_quizzes(p, course_id=COURSE),
        lambda n: quiz_node(n),
        quiz.MAX_QUIZZES,
    ),
    "quiz attempts": (
        lambda p: quiz.parse_attempts(p, course_id=COURSE, quiz_id="4401", user_id="9001"),
        lambda n: attempt_node(n),
        quiz.MAX_ATTEMPTS,
    ),
    "forums": (
        lambda p: disc.parse_forums(p, course_id=COURSE),
        lambda n: {**forum_node(), "ForumId": n},
        disc.MAX_FORUMS,
    ),
}


@pytest.mark.parametrize("name", sorted(LISTINGS))
def test_duplicate_provider_ids_fail_closed_never_silently_merge(name: str) -> None:
    parse, make, _ = LISTINGS[name]
    parse(page(make(1), make(2)))
    with pytest.raises(ProviderEndpointChangedError):
        parse(page(make(7), make(7)))


@pytest.mark.parametrize("name", sorted(LISTINGS))
def test_pagination_boundaries_are_reported_and_bounded(name: str) -> None:
    parse, make, limit = LISTINGS[name]
    complete = parse(page(make(1)))
    assert complete.has_more is False
    flagged = parse({"Next": "https://example.invalid/next?bookmark=1", "Objects": [make(1)]})
    assert flagged.has_more is True  # reported, never followed
    # An empty page is a valid empty listing, not an error and not "nothing exists".
    assert parse(page()) is not None
    # Exactly the limit is accepted; one more is refused.
    parse(page(*(make(n) for n in range(1, limit + 1))))
    with pytest.raises(ProviderEndpointChangedError):
        parse(page(*(make(n) for n in range(1, limit + 2))))
    # A bare array is accepted; a bare scalar / wrong container is not.
    parse([make(1)])
    for bad in ("text", 7, None, {"Objects": [make(1)]}, {"Next": 5, "Objects": []}):
        with pytest.raises(ProviderEndpointChangedError):
            parse(bad)


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30T14:00:00.000Z",  # impossible day
        "2026-13-01T14:00:00.000Z",  # impossible month
        "2026-03-10T25:00:00.000Z",  # impossible hour
        "2026-03-10T14:00:00",  # no zone: timezone unknown
        "2026-03-10T14:00:00+05:00",  # offset instead of the documented UTC form
        "2026-03-10T14:00:00.000z",  # lower-case designator
        "2026-03-10",  # date only
        " 2026-03-10T14:00:00.000Z",  # padded
        "2026-03-10T14:00:00.000Z\n",  # trailing newline
        "yesterday",
        "",
        0,
        1_773_000_000,  # epoch number
    ],
)
def test_malformed_or_zone_less_timestamps_are_rejected_not_assumed_utc(value: Any) -> None:
    with pytest.raises(ProviderEndpointChangedError):
        cal.parse_events(page(calendar_event(1, StartDateTime=value)), course_id=COURSE)
    with pytest.raises(ProviderEndpointChangedError):
        quiz.parse_quizzes(page({**quiz_node(), "DueDate": value}), course_id=COURSE)
    with pytest.raises(ProviderEndpointChangedError):
        disc.parse_post_page(
            page({**post_node(), "DatePosted": value}),
            course_id=COURSE,
            forum_id="11",
            topic_id="22",
        )


def test_null_and_documented_timestamps_are_preserved_exactly() -> None:
    event = cal.parse_events(page(calendar_event(1)), course_id=COURSE).events[0]
    assert event.start_utc == "2026-03-10T14:00:00.000Z"  # no conversion, no local-time guess
    open_ended = cal.parse_events(page(calendar_event(2, EndDateTime=None)), course_id=COURSE)
    assert open_ended.events[0].end_utc is None  # an unknown end stays unknown
    with pytest.raises(ProviderEndpointChangedError):  # a timed event must have a start
        cal.parse_events(page(calendar_event(3, StartDateTime=None)), course_id=COURSE)


def test_provider_order_is_preserved_by_parsers_and_never_assumed_sorted() -> None:
    listing = cal.parse_events(
        page(calendar_event(3), calendar_event(1), calendar_event(2)), course_id=COURSE
    )
    assert [e.event_id for e in listing.events] == ["3", "1", "2"]


def test_content_structure_edge_cases() -> None:
    parse = TARGETS["content.parse_content_tree"][0]
    empty = parse({"Modules": []})
    assert empty.node_count == 0 and empty.modules == () and empty.completeness == "unknown"
    assert parse({"Modules": [module(1, "Empty module")]}).node_count == 1
    shared = module(2, "Shared")
    cyclic = module(1, "Loop", modules=[shared])
    shared["Modules"].append(cyclic)  # a true object cycle (not producible from JSON text)
    with pytest.raises((ProviderEndpointChangedError, RecursionError)) as caught:
        parse({"Modules": [cyclic]})
    assert caught.type is ProviderEndpointChangedError
    too_deep: dict[str, Any] = module(1, "leaf")
    for level in range(2, 15):
        too_deep = module(level, f"level {level}", modules=[too_deep])
    with pytest.raises(ProviderEndpointChangedError):
        parse({"Modules": [too_deep]})
    with pytest.raises(ProviderEndpointChangedError):  # topic referencing a different course
        parse({"Modules": [module(1, "A", topics=[{**topic(5), "OrgUnitId": 999}])]})
    with pytest.raises(ProviderEndpointChangedError):  # the same id under two parents
        parse({"Modules": [module(1, "A", [topic(5)]), module(2, "B", [topic(5)])]})
