"""Student-facing guidance: course-selection errors, id hints and help. Fictional data only."""

from __future__ import annotations

import json
import re

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.course_guidance import MAX_LISTED_MATCHES, course_error_message
from d2l_cli.course_resolver import AmbiguousCourseError, CourseResolutionError, resolve_course
from d2l_cli.models.course import Course

runner = CliRunner()


def course(cid: str, code: str, name: str, *, active: bool = True, access: bool = True) -> Course:
    return Course(cid, code, name, "Fall 2026", active, access, False, None, None)


COURSES = [
    course("11", "CS101", "Intro to Computing"),
    course("12", "CS102", "Intro to Computing II"),
    course("20", "BIO200", "Cell Biology"),
    course("30", "OLD100", "Retired Course", active=False),
]


class Courses:
    def __init__(self, values: list[Course]) -> None:
        self.values = values
        self.calls = 0

    def list_courses(self) -> list[Course]:
        self.calls += 1
        return self.values


class Auth:
    def header_provider(self) -> dict[str, str]:
        return {}


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> Courses:
    service = Courses(list(COURSES))
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_course_service", lambda *_: service)
    return service


def clean(value: str) -> str:
    return value


def flat(text: str) -> str:
    """Help text without rich's box-drawing frame, so a wrapped phrase can be matched."""
    return " ".join(re.sub(r"[─-╿|]", " ", text).split())


# ------------------------------------------------------------------ message builder


def test_ambiguous_message_lists_candidates_and_says_how_to_narrow() -> None:
    with pytest.raises(AmbiguousCourseError) as caught:
        resolve_course("intro", COURSES)
    message = course_error_message(caught.value, clean)
    assert message.startswith("course query is ambiguous: ")
    assert "11 CS101 Intro to Computing (Fall 2026)" in message
    assert "12 CS102 Intro to Computing II (Fall 2026)" in message
    assert "numeric course id" in message and "more specific" in message
    assert "more;" not in message  # nothing was cut


def test_ambiguous_message_reports_how_many_candidates_were_cut() -> None:
    many = [course(str(100 + i), f"MATH{i}", "Mathematics") for i in range(MAX_LISTED_MATCHES + 3)]
    with pytest.raises(AmbiguousCourseError) as caught:
        resolve_course("math", many)
    message = course_error_message(caught.value, clean)
    assert message.count("Mathematics") == MAX_LISTED_MATCHES
    assert " and 3 more;" in message


def test_ambiguous_message_bounds_long_names_and_uses_the_sanitizer() -> None:
    wide = [course("1", "AAA", "X" * 500), course("2", "AAB", "Y" * 500)]
    with pytest.raises(AmbiguousCourseError) as caught:
        resolve_course("aa", wide)
    message = course_error_message(caught.value, lambda v: v.replace("X", "x"))
    assert "X" not in message and len(message) < 400


@pytest.mark.parametrize(
    ("query", "phrase", "next_step"),
    [
        ("zzz", "course not found", "d2l courses list"),
        ("30", "course is inactive or inaccessible", "d2l courses list"),
        ("999", "course not found", "d2l courses list"),
    ],
)
def test_not_found_and_inactive_name_a_next_step(query: str, phrase: str, next_step: str) -> None:
    with pytest.raises(CourseResolutionError) as caught:
        resolve_course(query, COURSES)
    message = course_error_message(caught.value, clean)
    assert message.startswith(phrase) and next_step in message


def test_unknown_resolution_text_is_passed_through_unchanged() -> None:
    assert course_error_message(CourseResolutionError("something else"), clean) == "something else"


# ------------------------------------------------------------------ command behaviour


@pytest.mark.parametrize("exe", ["d2l", "d2l-student"])
def test_resolve_ambiguity_never_picks_a_course_and_stdout_stays_empty(
    wired: Courses, exe: str
) -> None:
    result = runner.invoke(cli.app, ["courses", "resolve", "intro", "--json"], prog_name=exe)
    assert result.exit_code == 1 and result.stdout == ""
    assert "ambiguous" in result.stderr and "CS101" in result.stderr and "CS102" in result.stderr
    assert "numeric course id" in result.stderr
    assert wired.calls == 1  # only the course listing already required; no extra lookups


def test_resolve_not_found_points_to_course_list(wired: Courses) -> None:
    result = runner.invoke(cli.app, ["courses", "resolve", "astronomy"])
    assert result.exit_code == 1 and result.stdout == ""
    assert "course not found" in result.stderr and "d2l courses list" in result.stderr


def test_resolve_success_output_is_unchanged(wired: Courses) -> None:
    text = runner.invoke(cli.app, ["courses", "resolve", "BIO200"])
    assert text.exit_code == 0 and text.stdout == "20\tBIO200\tCell Biology\n"
    as_json = runner.invoke(cli.app, ["courses", "resolve", "BIO200", "--json"])
    assert list(json.loads(as_json.stdout)) == ["course"]


class Snapshots:
    """Stands in for the snapshot service: resolves queries exactly as the real one would."""

    def get_snapshot(self, **kwargs: object) -> object:
        queries = kwargs["course_queries"]
        assert isinstance(queries, tuple)
        for query in queries:
            resolve_course(query, COURSES)
        raise AssertionError("an ambiguous query must not reach a read")


@pytest.mark.parametrize(
    "command",
    [
        ["grades", "overview"],
        ["assignments", "dashboard"],
        ["announcements", "overview"],
        ["student", "overview"],
    ],
)
def test_view_commands_use_the_same_guidance(
    wired: Courses, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: Snapshots())
    result = runner.invoke(cli.app, [*command, "--course", "intro", "--json"])
    assert result.exit_code == 1 and result.stdout == ""
    assert "numeric course id" in result.stderr and "CS102" in result.stderr


@pytest.mark.parametrize(
    "argv",
    [
        ["content", "tree", "--course", "intro-to-cs"],
        ["content", "search", "--course", "CS101", "--query", "week"],
        ["syllabus", "find", "--course", "CS101"],
    ],
)
def test_a_non_numeric_course_id_says_how_to_find_the_id(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    def boom() -> None:
        raise AssertionError("credentials/config must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", boom)
    result = runner.invoke(cli.app, argv)
    assert result.exit_code == 2 and result.stdout == ""
    assert "numeric" in result.stderr and "d2l courses resolve" in result.stderr


def test_non_course_numeric_hint_is_not_added_to_other_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    argv = ["syllabus", "fetch", "--course", "42", "--topic", "abc", "--json"]
    result = runner.invoke(cli.app, argv)
    assert result.exit_code == 2
    assert "--topic must be a numeric Brightspace id" in result.stderr
    assert "courses resolve" not in result.stderr


# ------------------------------------------------------------------ help


@pytest.mark.parametrize("exe", ["d2l", "d2l-student"])
def test_root_help_separates_offline_from_login_commands(exe: str) -> None:
    result = runner.invoke(cli.app, ["--help"], prog_name=exe, terminal_width=200)
    assert result.exit_code == 0
    text = flat(result.stdout)
    assert "Works offline (no login, no network)" in text
    assert "d2l snapshot compare" in text and "needs a login" in text
    assert "d2l courses resolve" in text
    # The established guidance is still present.
    assert "Getting started: d2l setup" in text and "Exit codes:" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["assignments", "list"],
        ["grades", "list"],
        ["announcements", "list"],
        ["calendar", "list"],
        ["quizzes", "list"],
        ["discussions", "forums"],
        ["content", "tree"],
        ["content", "search"],
        ["syllabus", "find"],
    ],
)
def test_course_option_help_no_longer_points_at_a_listing_without_ids(argv: list[str]) -> None:
    result = runner.invoke(cli.app, [*argv, "--help"], terminal_width=200)
    text = flat(result.stdout)
    assert result.exit_code == 0
    assert "d2l courses resolve" in text and "see 'd2l courses list'" not in text


def test_unknown_command_and_invalid_flag_are_usage_errors() -> None:
    unknown = runner.invoke(cli.app, ["bogus"])
    assert unknown.exit_code == 2 and "No such command" in unknown.stderr
    flag = runner.invoke(cli.app, ["courses", "list", "--nope"])
    assert flag.exit_code == 2 and "No such option" in flag.stderr
    missing = runner.invoke(cli.app, ["content", "tree"])
    assert missing.exit_code == 2 and "--course" in missing.stderr


# ------------------------------------------------------------------ course-count limit


class ManyCourses:
    """A snapshot service backed by 15 active courses and the real selection rules."""

    def __init__(self) -> None:
        from d2l_cli.snapshot_service import SnapshotService

        self.reads = 0
        values = [course(str(i), f"C{i:03d}", f"Course {i}") for i in range(1, 16)]

        class Reader:
            def __getattr__(inner, name: str) -> object:  # noqa: N805
                def read(*_: object) -> object:
                    self.reads += 1
                    raise AssertionError("no per-course read may happen past the limit")

                return read

        self.service = SnapshotService(Courses(values), Reader(), Reader(), Reader())

    def get_snapshot(self, **kwargs: object) -> object:
        return self.service.get_snapshot(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "argv",
    [
        ["student", "overview"],
        ["grades", "overview"],
        ["assignments", "dashboard"],
        ["announcements", "overview"],
        ["snapshot"],
    ],
)
def test_too_many_courses_says_what_happened_and_how_to_proceed(
    wired: Courses, monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    many = ManyCourses()
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: many)
    result = runner.invoke(cli.app, argv)
    assert result.exit_code == 1 and result.stdout == "" and many.reads == 0
    assert "15 courses were selected but --max-courses is 10" in result.stderr
    assert "no course was read" in result.stderr
    assert "--max-courses" in result.stderr and "--course" in result.stderr
    assert "normalized data is invalid" not in result.stderr


def test_raising_the_limit_to_fit_works_and_the_message_names_the_ceiling(
    wired: Courses, monkeypatch: pytest.MonkeyPatch
) -> None:
    from d2l_cli.course_guidance import course_limit_message
    assert "up to 20" in course_limit_message(15, 10)
    beyond = course_limit_message(25, 20)
    assert "more than the maximum of 20" in beyond and "narrow" in beyond


def test_other_value_errors_keep_the_generic_message(
    wired: Courses, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def get_snapshot(self, **_: object) -> object:
            raise ValueError("something unrelated")

    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: Broken())
    result = runner.invoke(cli.app, ["grades", "overview"])
    assert result.exit_code == 1
    assert "course selection or normalized data is invalid" in result.stderr
