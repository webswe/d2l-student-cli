"""Course discovery: opt-in ids, match explanations, resolver precedence, documented ordering."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.course_resolver import (
    AmbiguousCourseError,
    CourseResolutionError,
    resolve_course,
    resolve_course_explained,
)
from d2l_cli.models.course import Course
from tests.test_academic_views_cli import build, course

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character


def mk(
    cid: str,
    code: str,
    name: str,
    semester: str = "Fall 2026",
    *,
    active: bool = True,
    access: bool = True,
) -> Course:
    return Course(cid, code, name, semester, active, access, False, None, None)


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


def wire(monkeypatch: pytest.MonkeyPatch, values: list[Course]) -> Courses:
    service = Courses(values)
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_course_service", lambda *_: service)
    return service


SAMPLE = [
    mk("1001", "CS101", "Intro to Computing"),
    mk("1002", "CS102", "Intro to Computing II", "Spring 2027"),
    mk("2000", "BIO200", "Cell Biology"),
    mk("3000", "OLD100", "Retired Course", active=False),
    mk("4000", "ENG300", "Closed Course", access=False),
]


# ------------------------------------------------------------------ courses list --ids


def test_default_text_listing_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    wire(monkeypatch, SAMPLE)
    result = runner.invoke(cli.app, ["courses", "list"])
    assert result.exit_code == 0
    assert result.stdout.splitlines()[0] == "CS101\tIntro to Computing\tFall 2026"
    assert all(line.count("\t") == 2 for line in result.stdout.splitlines())


def test_ids_flag_adds_the_id_as_a_first_column_only(monkeypatch: pytest.MonkeyPatch) -> None:
    service = wire(monkeypatch, SAMPLE)
    plain = runner.invoke(cli.app, ["courses", "list"]).stdout.splitlines()
    with_ids = runner.invoke(cli.app, ["courses", "list", "--ids"])
    assert with_ids.exit_code == 0 and with_ids.stderr == ""
    rows = with_ids.stdout.splitlines()
    assert rows[0] == "1001\tCS101\tIntro to Computing\tFall 2026"
    assert [r.split("\t", 1)[1] for r in rows] == plain  # same rows, same order, id prepended
    assert service.calls == 2  # one course-list read per invocation, no extra lookups


def test_ids_flag_leaves_json_byte_identical(monkeypatch: pytest.MonkeyPatch) -> None:
    wire(monkeypatch, SAMPLE)
    base = runner.invoke(cli.app, ["courses", "list", "--json"])
    flagged = runner.invoke(cli.app, ["courses", "list", "--json", "--ids"])
    assert flagged.exit_code == 0 and flagged.stdout == base.stdout
    assert [c["id"] for c in json.loads(base.stdout)["courses"]][:2] == ["1001", "1002"]


def test_ids_listing_sanitizes_hostile_and_keeps_non_latin_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hostile = mk("12\x1b[31m3", "C\x07S", "课程 " + RLO + "evil\x1b[2J", "秋 2026")
    wire(monkeypatch, [hostile])
    out = runner.invoke(cli.app, ["courses", "list", "--ids"]).stdout
    assert "\x1b" not in out and "\x07" not in out and "" + RLO + "" not in out
    assert "课程" in out and out.count("\t") == 3


def test_ids_listing_handles_missing_optional_fields_and_empty_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire(monkeypatch, [mk("7", "", "Untitled", "")])
    assert runner.invoke(cli.app, ["courses", "list", "--ids"]).stdout == "7\t\tUntitled\t\n"
    wire(monkeypatch, [])
    result = runner.invoke(cli.app, ["courses", "list", "--ids"])
    assert result.exit_code == 0 and result.stdout == "No courses found.\n"


def test_twenty_courses_are_listed_in_provider_order_with_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    many = [mk(str(900 - i), f"C{i:02d}", f"Course {i}") for i in range(20)]
    wire(monkeypatch, many)
    rows = runner.invoke(cli.app, ["courses", "list", "--ids"]).stdout.splitlines()
    assert [r.split("\t")[0] for r in rows] == [c.id for c in many]  # provider order kept


@pytest.mark.parametrize("exe", ["d2l", "d2l-student"])
def test_ids_flag_is_documented_in_help_for_both_executables(exe: str) -> None:
    argv = ["courses", "list", "--help"]
    result = runner.invoke(cli.app, argv, prog_name=exe, terminal_width=160)
    flat = " ".join(result.stdout.replace("│", " ").split())
    assert "--ids" in flat and "numeric id" in flat


# ------------------------------------------------------------------ resolve --explain


@pytest.mark.parametrize(
    ("query", "expected_id", "label"),
    [
        ("1002", "1002", "course id"),
        ("cs 101", "1001", "exact course code"),
        ("CELL BIOLOGY", "2000", "exact course name"),
        ("bio", "2000", "unique prefix of a course code or name"),
        ("cell bio", "2000", "unique prefix of a course code or name"),
        ("ology", "2000", "unique substring of a course code or name"),
    ],
)
def test_explain_names_the_matching_rule_on_stderr_and_keeps_stdout(
    monkeypatch: pytest.MonkeyPatch, query: str, expected_id: str, label: str
) -> None:
    wire(monkeypatch, SAMPLE)
    plain = runner.invoke(cli.app, ["courses", "resolve", query])
    explained = runner.invoke(cli.app, ["courses", "resolve", query, "--explain"])
    assert plain.exit_code == explained.exit_code == 0
    assert explained.stdout == plain.stdout and plain.stdout.startswith(f"{expected_id}\t")
    assert plain.stderr == "" and explained.stderr == f"matched by: {label}\n"


def test_explain_never_softens_an_ambiguous_or_missing_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire(monkeypatch, SAMPLE)
    ambiguous = runner.invoke(cli.app, ["courses", "resolve", "intro", "--explain"])
    assert ambiguous.exit_code == 1 and ambiguous.stdout == ""
    assert "ambiguous" in ambiguous.stderr and "matched by" not in ambiguous.stderr
    for query in ("astronomy", "3000", "4000"):
        result = runner.invoke(cli.app, ["courses", "resolve", query, "--explain"])
        assert result.exit_code == 1 and result.stdout == "" and "matched by" not in result.stderr


def test_explain_is_refused_with_json_before_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> None:
        raise AssertionError("config must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", boom)
    result = runner.invoke(cli.app, ["courses", "resolve", "x", "--json", "--explain"])
    assert result.exit_code == 2 and result.stdout == ""
    assert "--explain" in result.stderr and "--json" in result.stderr


def test_json_resolution_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    wire(monkeypatch, SAMPLE)
    result = runner.invoke(cli.app, ["courses", "resolve", "BIO200", "--json"])
    payload = json.loads(result.stdout)
    assert list(payload) == ["course"] and payload["course"]["id"] == "2000"
    assert result.stderr == ""


# ------------------------------------------------------------------ resolver contract


QUERIES = [
    "1001", "CS101", "cs-101", "Cell Biology", "bio", "intro", "computing ii", "ology",
    "retired", "3000", "4000", "nothing", "CS",
]


@pytest.mark.parametrize("query", QUERIES)
def test_explained_resolution_agrees_with_the_plain_resolver(query: str) -> None:
    try:
        expected = resolve_course(query, SAMPLE)
    except AmbiguousCourseError as exc:
        with pytest.raises(AmbiguousCourseError) as caught:
            resolve_course_explained(query, SAMPLE)
        assert caught.value.matches == exc.matches
    except CourseResolutionError as exc:
        with pytest.raises(CourseResolutionError, match=str(exc)):
            resolve_course_explained(query, SAMPLE)
    else:
        assert resolve_course_explained(query, SAMPLE)[0] == expected


def test_precedence_is_unchanged_code_before_name_before_prefix_before_substring() -> None:
    mixed = [
        mk("1", "ALGO", "Intro"),
        mk("2", "X1", "algo"),  # a name match for the same text, but the code stage wins first
        mk("3", "ALGORITHMS", "Other"),
    ]
    assert resolve_course_explained("algo", mixed) == (mixed[0], "exact course code")
    assert resolve_course_explained("algor", mixed)[1] == "unique prefix of a course code or name"
    assert resolve_course_explained("gorithm", mixed)[1].startswith("unique substring")


def test_duplicate_names_and_codes_are_ambiguous_never_first_wins() -> None:
    dups = [mk("1", "A1", "Same Name"), mk("2", "A2", "Same Name"), mk("3", "B1", "Other")]
    with pytest.raises(AmbiguousCourseError) as by_name:
        resolve_course_explained("same name", dups)
    assert [c.id for c in by_name.value.matches] == ["1", "2"]
    same_code = [mk("1", "A1", "One"), mk("2", "A1", "Two")]
    with pytest.raises(AmbiguousCourseError):
        resolve_course_explained("a1", same_code)


def test_non_latin_and_very_long_names_resolve_and_bound_the_error_text() -> None:
    names = [mk("1", "课101", "课程一"), mk("2", "L", "L" * 5000 + " alpha")]
    assert resolve_course_explained("课程一", names)[1] == "exact course name"
    prefix = "unique prefix of a course code or name"
    assert resolve_course_explained("l" * 150, names) == (names[1], prefix)


@pytest.mark.parametrize("bad", ["", "   ", "x\x1b[2J", "a" * 201, "\U0001f600"])
def test_malformed_queries_are_refused(bad: str) -> None:
    with pytest.raises(CourseResolutionError):
        resolve_course_explained(bad, SAMPLE)


# ------------------------------------------------------------------ ordering contract


def test_cross_course_views_keep_the_documented_numeric_id_string_order() -> None:
    """Compatibility decision: course ids order as strings (1, 10, 2); see ACADEMIC_VIEWS.md."""
    values = [course("2", "TWO"), course("10", "TEN"), course("1", "ONE")]
    service, _, _ = build(values)
    snapshot = service.get_snapshot(
        sources=("grades",), active_only=True, max_courses=10, provider_order=True
    )
    assert [entry.course.id for entry in snapshot.courses] == ["1", "10", "2"]
