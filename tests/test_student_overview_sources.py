"""`student overview --source`: explicit selection, honest "not requested", no extra reads."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import AuthExpiredError, ProviderEndpointChangedError
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from tests.test_academic_views_cli import Auth, Reader, build, course, grade, run

RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


def wire(monkeypatch: pytest.MonkeyPatch, *courses: object) -> Reader:
    service, _, reader = build(list(courses))  # type: ignore[arg-type]
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return reader


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    rdr = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    rdr.assignments["1"] = (
        Assignment("1", "1", "Essay", None, None, datetime(2026, 12, 5, 9)),
        Assignment("2", "1", "Undated", None, None),
    )
    rdr.grades["1"] = (grade("1", "Quiz 1"), grade("1", "Quiz 1", g="8/10"))
    rdr.announcements["2"] = (Announcement("2", "7", "Hello", "Body", "/d"),)
    return rdr


def overview(*args: str) -> dict[str, object]:
    code, out, _ = run("student", "overview", "--json", *args)
    assert code == 0, out
    return json.loads(out)  # type: ignore[no-any-return]


# ------------------------------------------------------------------ defaults unchanged


def test_default_reads_all_three_sources_and_keeps_the_original_shape(reader: Reader) -> None:
    payload = overview()
    assert "requested_sources" not in payload
    assert payload["totals"] == {
        "observed_assignment_count": 2,
        "recognized_due_date_count": 1,
        "observed_grade_item_count": 2,
        "observed_announcement_count": 1,
    }
    assert len(reader.calls) == 6


def test_naming_all_three_sources_is_identical_to_the_default(reader: Reader) -> None:
    default = overview()
    explicit = overview(
        "--source", "announcements", "--source", "assignments", "--source", "grades"
    )
    default.pop("generated_at"), explicit.pop("generated_at")
    assert default == explicit


# ------------------------------------------------------------------ source selection


@pytest.mark.parametrize(
    ("chosen", "expected_calls"),
    [
        (["assignments"], {("assignments", "1"), ("assignments", "2")}),
        (["grades"], {("grades", "1"), ("grades", "2")}),
        (["announcements"], {("announcements", "1"), ("announcements", "2")}),
        (
            ["grades", "assignments"],
            {(s, c) for s in ("assignments", "grades") for c in ("1", "2")},
        ),
    ],
)
def test_only_requested_sources_are_read(
    reader: Reader, chosen: list[str], expected_calls: set[tuple[str, str]]
) -> None:
    args = [x for name in chosen for x in ("--source", name)]
    payload = overview(*args)
    assert set(reader.calls) == expected_calls
    assert len(reader.calls) == len(expected_calls)  # no duplicate reads
    assert payload["requested_sources"] == [
        s for s in ("assignments", "grades", "announcements") if s in chosen
    ]


def test_unrequested_counts_are_null_never_zero(reader: Reader) -> None:
    payload = overview("--source", "assignments")
    totals = payload["totals"]
    assert totals["observed_assignment_count"] == 2  # type: ignore[index]
    assert totals["observed_grade_item_count"] is None  # type: ignore[index]
    assert totals["observed_announcement_count"] is None  # type: ignore[index]
    for entry in payload["courses"]:  # type: ignore[attr-defined]
        assert set(entry["sources"]) == {"assignments"}
        assert entry["observed_grade_item_count"] is None
        assert entry["observed_announcement_count"] is None
    assert set(payload["sources"]) == {"assignments"}  # type: ignore[arg-type]


def test_text_distinguishes_not_requested_from_read_failed_and_empty(reader: Reader) -> None:
    reader.assignments["2"] = BROKEN
    code, out, _ = run("student", "overview", "--source", "assignments", "--source", "grades")
    assert code == 0
    assert "Not requested (not read, not zero): announcements." in out
    assert "announcements: not requested" in out
    assert "assignments: read failed" in out  # BIO200 failed read
    assert "announcement(s)" not in out.split("Sources requested")[0]  # no announcement total
    _, md, _ = run("student", "overview", "--source", "grades", "--format", "markdown")
    assert "assignments: not requested" in md and "announcements: not requested" in md


def test_a_successful_zero_is_not_confused_with_not_requested(reader: Reader) -> None:
    payload = overview("--source", "announcements")
    first = payload["courses"][0]  # type: ignore[index]
    assert first["observed_announcement_count"] == 0  # successful, empty
    assert first["observed_assignment_count"] is None  # not requested
    assert payload["totals"]["observed_announcement_count"] == 1  # type: ignore[index]


def test_partial_failure_with_a_subset_is_marked_and_scoped_to_that_subset(reader: Reader) -> None:
    reader.grades["2"] = BROKEN
    reader.assignments["2"] = BROKEN  # a failure in an unrequested source must not count
    payload = overview("--source", "grades")
    assert payload["partial"] is True
    assert payload["sources"]["grades"] == {"courses_succeeded": 1, "courses_failed": 1}  # type: ignore[index]
    clean = overview("--source", "announcements")
    assert clean["partial"] is False


def test_total_failure_of_the_requested_source_exits_one(reader: Reader) -> None:
    reader.grades["1"] = BROKEN
    reader.grades["2"] = BROKEN
    assert run("student", "overview", "--source", "grades")[0] == 1
    assert run("student", "overview", "--source", "announcements")[0] == 0  # other source is fine


def test_auth_expiry_is_fatal_for_a_subset(reader: Reader) -> None:
    reader.grades["1"] = AuthExpiredError("expired")  # type: ignore[assignment]
    code, out, err = run("student", "overview", "--json", "--source", "grades")
    assert code != 0 and "private.example" not in out + err


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "quizzes"],
        ["--source", "grades", "--source", "grades"],
        ["--source", ""],
        ["--source", "Grades"],
        ["--source", "grades,assignments"],
    ],
)
def test_invalid_source_selection_fails_before_credentials(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.setattr(
        cli, "_load_cli_config", lambda: (_ for _ in ()).throw(AssertionError("no"))
    )
    code, _, err = run("student", "overview", *args)
    assert code == 2 and "--source must be" in err


# ------------------------------------------------------------------ focused workflows


def test_focused_single_course_report_reads_only_that_course_and_source(
    reader: Reader,
) -> None:
    code, out, _ = run(
        "student", "overview", "--course", "ART100", "--source", "assignments", "--source", "grades"
    )
    assert code == 0
    assert set(reader.calls) == {("assignments", "1"), ("grades", "1")}
    assert "ART100" in out and "BIO200" not in out
    assert "missing displayed grade" not in out  # no judgment about grades


def test_missing_grade_values_and_no_announcement_timestamps_make_no_claims(
    reader: Reader,
) -> None:
    _, out, _ = run("student", "overview")
    lowered = out.lower()
    for forbidden in ("average", "passing", "failing", "unread", "new announcement", "overdue"):
        assert forbidden not in lowered


def test_hostile_course_and_record_text_is_inert_in_every_format(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from d2l_cli.models.course import Course

    hostile = Course(
        "1",
        f"X{RLO}\x1b[31m",
        "[click](javascript:alert(1)) <script>",
        "Fall",
        True,
        True,
        False,
        None,
        None,
    )
    wire(monkeypatch, hostile)
    for fmt in ("text", "markdown"):
        code, out, _ = run("student", "overview", "--source", "grades", "--format", fmt)
        assert code == 0 and RLO not in out and "\x1b" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out


def test_empty_results_are_reported_as_observed_zero_not_a_conclusion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire(monkeypatch, course("1", "ART100"))
    payload = overview("--source", "assignments")
    assert payload["totals"]["observed_assignment_count"] == 0  # type: ignore[index]
    assert payload["provider_totals_verified"] is False
    _, out, _ = run("student", "overview", "--source", "assignments")
    assert "Counts are observed" in out or "observed only" in out


def test_long_records_do_not_inflate_output(monkeypatch: pytest.MonkeyPatch) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.grades["1"] = tuple(grade("1", "L" * 5000 + str(n)) for n in range(300))
    code, out, _ = run("student", "overview", "--source", "grades", "--format", "markdown")
    assert code == 0 and len(out) < 5000
