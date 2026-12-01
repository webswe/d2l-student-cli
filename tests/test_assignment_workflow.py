"""Assignment dashboard workflow: date summary, filtered-empty clarity, partial failures, scale."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import ProviderEndpointChangedError
from d2l_cli.models.assignment import Assignment
from tests.test_academic_views_cli import Auth, Reader, build, course, run

RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


def wire(monkeypatch: pytest.MonkeyPatch, *courses: object) -> Reader:
    service, _, reader = build(list(courses))  # type: ignore[arg-type]
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return reader


def a(aid: str, cid: str, name: str, due: datetime | None = None) -> Assignment:
    return Assignment(aid, cid, name, None, None, due)


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    rdr = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    rdr.assignments["1"] = (
        a("10", "1", "Essay", datetime(2026, 12, 5, 23, 59)),
        a("11", "1", "Undated project"),
    )
    rdr.assignments["2"] = (a("20", "2", "Lab", datetime(2026, 12, 1, 8, 0)),)
    return rdr


# ------------------------------------------------------------------ date summary


def test_text_summarizes_recognized_versus_missing_due_dates(reader: Reader) -> None:
    code, out, _ = run("assignments", "dashboard")
    assert code == 0
    assert "Of the 3 shown: 2 with a recognized displayed due date, 1 with none." in out


def test_summary_counts_only_what_is_shown(reader: Reader) -> None:
    _, out, _ = run("assignments", "dashboard", "--sort", "due", "--limit", "2")
    assert "Of the 2 shown: 2 with a recognized displayed due date, 0 with none." in out
    _, out, _ = run("assignments", "dashboard", "--search", "undated")
    assert "Of the 1 shown: 0 with a recognized displayed due date, 1 with none." in out


def test_summary_is_absent_when_nothing_is_shown(reader: Reader) -> None:
    _, out, _ = run("assignments", "dashboard", "--search", "zzz")
    assert "Of the" not in out


def test_markdown_gets_the_same_summary(reader: Reader) -> None:
    _, out, _ = run("assignments", "dashboard", "--format", "markdown")
    assert "Of the 3 shown: 2 with a recognized displayed due date, 1 with none." in out


# ------------------------------------------------------------------ filtered-empty clarity


@pytest.mark.parametrize(
    "extra",
    [["--search", "zzz"], ["--due-date", "recognized", "--search", "undated"]],
)
def test_a_filter_that_hides_everything_says_so_instead_of_nothing_exists(
    reader: Reader, extra: list[str]
) -> None:
    code, out, _ = run("assignments", "dashboard", *extra)
    assert code == 0
    assert "No assignments to show." not in out
    assert "No assignments match the active filters; 3 observed assignment(s) were hidden" in out
    assert "not a sign that none exist" in out


def test_an_unfiltered_empty_source_keeps_the_plain_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire(monkeypatch, course("1", "ART100"))
    _, out, _ = run("assignments", "dashboard")
    assert "No assignments to show." in out and "match the active filters" not in out


def test_a_filtered_empty_view_with_a_failed_course_reports_both(reader: Reader) -> None:
    reader.assignments["2"] = BROKEN
    _, out, err = run("assignments", "dashboard", "--search", "zzz")
    assert "course(s) failed to read" in out and "not a complete answer" in out
    assert "match the active filters; 2 observed assignment(s) were hidden" in out
    assert "secret" not in out + err and "private.example" not in out + err


def test_json_is_unchanged_by_the_text_additions(reader: Reader) -> None:
    code, out, err = run("assignments", "dashboard", "--search", "zzz", "--json")
    payload = json.loads(out)
    assert code == 0 and err == ""
    assert payload["returned_item_count"] == 0 and payload["observed_assignment_count"] == 3
    assert payload["filters"]["matched_item_count"] == 0
    assert "summary" not in payload and "note" not in payload


# ------------------------------------------------------------------ dates and ordering


def test_due_sort_orders_by_displayed_wall_clock_and_puts_undated_last(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    tie = datetime(2026, 12, 5, 23, 59)
    rdr.assignments["1"] = (a("1", "1", "B-tie", tie), a("2", "1", "None-A"), a("3", "1", "Early",
        datetime(2026, 11, 1)))
    rdr.assignments["2"] = (a("4", "2", "A-tie", tie), a("5", "2", "None-B"))
    _, out, _ = run("assignments", "dashboard", "--sort", "due", "--json")
    names = [i["name"] for i in json.loads(out)["items"]]
    assert names == ["Early", "B-tie", "A-tie", "None-A", "None-B"]  # stable ties, undated last


def test_due_dates_are_timezone_naive_by_construction_and_keep_the_displayed_wall_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model refuses an asserted timezone; a wall-clock value in a DST gap is shown as is."""
    est = timezone(timedelta(hours=-5))
    for zone in (est, UTC):
        with pytest.raises(ValueError, match="timezone-naive"):
            a("1", "1", "Aware", datetime(2026, 3, 8, 2, 30, tzinfo=zone))
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.assignments["1"] = (
        a("1", "1", "Gap", datetime(2026, 3, 8, 2, 30)),  # a nonexistent local hour in US zones
        a("2", "1", "Fold", datetime(2026, 11, 1, 1, 30)),  # an ambiguous local hour
    )
    _, out, _ = run("assignments", "dashboard", "--json")
    due = {i["name"]: i["due_date"] for i in json.loads(out)["items"]}
    assert due == {"Gap": "2026-03-08T02:30:00", "Fold": "2026-11-01T01:30:00"}


# ------------------------------------------------------------------ partial failure across displays


def test_a_failed_course_is_never_an_empty_course_in_any_assignment_display(
    reader: Reader,
) -> None:
    reader.assignments["1"] = BROKEN
    for argv in (
        ["assignments", "dashboard"],
        ["assignments", "dashboard", "--format", "markdown"],
        ["student", "overview"],
    ):
        code, out, err = run(*argv)
        assert code == 0 and "ART100" in out
        assert "read failed" in out
        assert "secret" not in out + err and "private.example" not in out + err
    _, out, _ = run("assignments", "dashboard")
    assert "Lab" in out  # the successful course is preserved


# ------------------------------------------------------------------ scale and hostile text


@pytest.mark.parametrize("count", [1, 50, 500])
def test_large_workloads_render_bounded_and_correct(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    rdr = wire(monkeypatch, *(course(str(i), f"C{i}") for i in range(1, 6)))
    base = datetime(2026, 12, 1)
    for i in range(1, 6):
        rdr.assignments[str(i)] = tuple(
            a(str(i * 1000 + n), str(i), f"Task {n} " + "x" * 300, base + timedelta(hours=n))
            if n % 5
            else a(str(i * 1000 + n), str(i), f"Undated {n}")
            for n in range(count)
        )
    started = time.perf_counter()
    code, out, _ = run("assignments", "dashboard", "--sort", "due", "--limit", "200")
    elapsed = time.perf_counter() - started
    assert code == 0
    shown = min(200, count * 5)
    assert f"Showing {shown} of {count * 5} observed assignment(s)" in out
    assert max(len(line) for line in out.splitlines()) < 700  # long titles stay bounded
    assert elapsed < 30  # a generous sanity bound, not a benchmark


def test_hostile_assignment_names_cannot_inject_terminal_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.assignments["1"] = (a("1", "1", "Quiz\x1b[2J \u202eevil\x07 https://evil.example/x?t=s3"),)
    for argv in (
        ["assignments", "dashboard"],
        ["assignments", "dashboard", "--format", "markdown"],
    ):
        _, out, _ = run(*argv)
        assert "\x1b" not in out and "\x07" not in out and "\u202e" not in out
        assert "s3" not in out.replace("Quiz", "")
