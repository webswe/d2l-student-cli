"""Local academic-view filters: fictional data, no network, no credentials."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from test_academic_views_cli import Auth, Courses, Reader, build, course, grade, run

from d2l_cli import cli
from d2l_cli.academic_views import (
    ViewFilters,
    announcements_overview_json,
    assignments_dashboard_json,
    grades_overview_json,
    render_view_markdown,
    render_view_text,
)
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.text_search import normalize_search_text, validate_search_text


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> tuple[Courses, Reader]:
    service, courses, reader = build([course("2", "BIO200"), course("1", "ART100")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return courses, reader


def _snapshot(reader: Reader) -> object:
    service, _, _ = build([course("1", "ART100"), course("2", "BIO200")])
    return service, reader


def test_unfiltered_payloads_are_unchanged_v1_shape(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    reader.assignments["1"] = (Assignment("10", "1", "HW", None, None),)
    reader.announcements["1"] = (Announcement("1", "5", "T", "B", "/x"),)
    for cmd in (
        ("grades", "overview"),
        ("assignments", "dashboard"),
        ("announcements", "overview"),
    ):
        payload = json.loads(run(*cmd, "--json")[1])
        assert "filters" not in payload
        text = json.dumps(payload)
        assert "matched_" not in text and "courses_hidden" not in text
    grades = json.loads(run("grades", "overview", "--json")[1])
    assert set(grades["courses"][0]) == {
        "course",
        "source",
        "grade_item_count",
        "grade_items",
    }


def test_grade_search_is_case_insensitive_unicode_and_keeps_positions(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.grades["1"] = (
        grade("1", "Quiz 1", "A"),
        grade("1", "Ünïcode ÉXAM", "B"),
        grade("1", "Quiz 1", "C"),  # duplicate label retained
        grade("1", "Essay"),
    )
    payload = json.loads(run("grades", "overview", "--json", "--search", "QUIZ")[1])
    c = payload["courses"][0]
    assert [(g["index"], g["displayed_grade"]) for g in c["grade_items"]] == [(0, "A"), (2, "C")]
    assert c["grade_item_count"] == 4 and c["matched_grade_item_count"] == 2
    assert payload["filters"]["search_applied"] is True
    # Unicode case folding and compatibility forms.
    uni = json.loads(run("grades", "overview", "--json", "--search", "ünïcode éxam")[1])
    assert [g["index"] for g in uni["courses"][0]["grade_items"]] == [1]
    full_width = json.loads(run("grades", "overview", "--json", "--search", "ＱＵＩＺ")[1])
    assert len(full_width["courses"][0]["grade_items"]) == 2


def test_no_matches_is_distinct_from_failure_and_empty_source(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    reader.grades["2"] = ValueError("boom")
    payload = json.loads(run("grades", "overview", "--json", "--search", "zzz")[1])
    one, two = payload["courses"]
    assert one["source"]["status"] == "success" and one["grade_items"] == []
    assert one["matched_grade_item_count"] == 0 and one["grade_item_count"] == 1
    assert two["source"]["status"] == "failed" and two["matched_grade_item_count"] is None
    assert payload["partial"] is True  # filtering never hides a failed source
    out = run("grades", "overview", "--search", "zzz")[1]
    assert "No grade items to show." in out and "read failed" in out


def test_source_status_filter_hides_courses_but_not_partial(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.announcements["2"] = ValueError("x")
    ok = json.loads(run("announcements", "overview", "--json", "--source-status", "success")[1])
    assert [c["course"]["id"] for c in ok["courses"]] == ["1"]
    assert ok["partial"] is True and ok["filters"]["courses_hidden_by_source_status"] == 1
    failed = json.loads(run("announcements", "overview", "--json", "--source-status", "failed")[1])
    assert [c["course"]["id"] for c in failed["courses"]] == ["2"]
    assert failed["courses"][0]["announcements"] == []


def test_assignment_search_sort_name_and_limit_are_stable(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.assignments["1"] = (
        Assignment("10", "1", "essay b", None, None, datetime(2026, 12, 5)),
        Assignment("11", "1", "Essay A", None, None),
        Assignment("12", "1", "Lab", None, None),
    )
    reader.assignments["2"] = (
        Assignment("20", "2", "ESSAY A", None, None),
        Assignment("21", "2", "Essay A", None, None),
    )
    payload = json.loads(
        run("assignments", "dashboard", "--json", "--search", "essay", "--sort", "name")[1]
    )
    assert [i["id"] for i in payload["items"]] == ["11", "20", "21", "10"]
    assert payload["observed_assignment_count"] == 5
    assert payload["filters"]["matched_item_count"] == 4
    limited = json.loads(
        run(
            "assignments",
            "dashboard",
            "--json",
            "--search",
            "essay",
            "--sort",
            "name",
            "--limit",
            "2",
        )[1]
    )
    assert [i["id"] for i in limited["items"]] == ["11", "20"]
    assert limited["returned_item_count"] == 2 and limited["filters"]["matched_item_count"] == 4
    assert limited["observed_assignment_count"] == 5
    repeat = run("assignments", "dashboard", "--json", "--search", "essay", "--sort", "name")[1]
    assert json.loads(repeat)["items"] == payload["items"]  # deterministic


def test_dashboard_unknown_dates_survive_filters(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.assignments["1"] = (Assignment("10", "1", "Paper", None, None),)
    payload = json.loads(run("assignments", "dashboard", "--json", "--search", "paper")[1])
    item = payload["items"][0]
    assert item["due_date"] is None and item["due_date_recognized"] is False
    assert "overdue" not in json.dumps(payload).lower().replace("overdue/", "")


def test_announcement_search_matches_title_and_body_and_counts(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.announcements["1"] = (
        Announcement("1", "1", "Midterm room", "Bring ID", "/a"),
        Announcement("1", "2", "Welcome", "see the MIDTERM schedule", "/b"),
        Announcement("1", "3", "Other", None, "/c"),
    )
    payload = json.loads(run("announcements", "overview", "--json", "--search", "midterm")[1])
    c = payload["courses"][0]
    assert [a["announcement_id"] for a in c["announcements"]] == ["1", "2"]
    assert c["observed_announcement_count"] == 3 and c["matched_announcement_count"] == 2
    limited = json.loads(
        run(
            "announcements", "overview", "--json", "--search", "midterm", "--items-per-course", "1"
        )[1]
    )
    lc = limited["courses"][0]
    assert len(lc["announcements"]) == 1 and lc["omitted_by_item_limit"] == 1


def test_grade_items_per_course_limit(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.grades["1"] = tuple(grade("1", f"Item {i}", "A") for i in range(5))
    payload = json.loads(run("grades", "overview", "--json", "--items-per-course", "2")[1])
    c = payload["courses"][0]
    assert len(c["grade_items"]) == 2 and c["grade_item_count"] == 5
    assert c["omitted_by_item_limit"] == 3 and c["matched_grade_item_count"] == 5


def test_invalid_filters_exit_2_before_any_provider_access(
    wired: tuple[Courses, Reader],
) -> None:
    courses, reader = wired
    for args in (
        ("grades", "overview", "--search", ""),
        ("grades", "overview", "--search", "   "),
        ("grades", "overview", "--search", "x" * 101),
        ("grades", "overview", "--search", "a\x1b[31mb"),
        ("grades", "overview", "--search", "a\u202eb"),
        ("grades", "overview", "--source-status", "bogus"),
        ("grades", "overview", "--items-per-course", "0"),
        ("assignments", "dashboard", "--limit", "0"),
        ("assignments", "dashboard", "--limit", "501"),
        ("assignments", "dashboard", "--sort", "bogus"),
        ("announcements", "overview", "--source-status", "x"),
    ):
        code, out, err = run(*args)
        assert code == 2 and out == "", args
        assert "error:" in err
        assert "\x1b" not in err and "x" * 101 not in err
    assert courses.calls == 0 and reader.calls == []


def test_unknown_course_selection_with_filters_fails_cleanly(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    code, out, err = run("grades", "overview", "--course", "NOPE999", "--search", "quiz")
    assert code == 1 and out == "" and "error:" in err
    assert reader.calls == []


def test_malicious_provider_text_cannot_inject_through_search_or_render(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Quiz\x1b]0;pwned\x07 <script>[x](http://evil.test)", "A"),)
    text = run("grades", "overview", "--search", "quiz")[1]
    md = run("grades", "overview", "--search", "quiz", "--format", "markdown")[1]
    assert "\x1b" not in text and "\x07" not in text
    assert "<script>" not in md and "evil.test" not in md and "URL omitted" in md
    payload = json.loads(run("grades", "overview", "--json", "--search", "quiz")[1])
    assert payload["courses"][0]["matched_grade_item_count"] == 1


def test_filters_are_applied_in_text_and_markdown_renderers(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.assignments["1"] = (Assignment("10", "1", "Paper", None, None),)
    for extra in ((), ("--format", "markdown")):
        out = run("assignments", "dashboard", "--search", "paper", *extra)[1]
        assert "Local filters applied" in out and "matched the local filters" in out
    assert "Local filters applied" not in run("assignments", "dashboard")[1]


def test_view_payload_renderers_accept_filtered_payloads_directly() -> None:
    service, _, reader = build([course("1", "ART100")])
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    snap = service.get_snapshot(sources=("grades",), provider_order=True)
    payload = grades_overview_json(snap, filters=ViewFilters(validate_search_text("quiz")))
    assert "Local filters applied" in render_view_text(payload)
    assert "Local filters applied" in render_view_markdown(payload)


def test_normalize_and_validate_helpers() -> None:
    assert normalize_search_text("  ＱＵＩＺ\t1 ") == "quiz 1"
    assert validate_search_text("Straße") == "strasse"
    for bad in ("", " ", "\u200b", "a" * 101, "a\x00b"):
        with pytest.raises(ValueError):
            validate_search_text(bad)


def test_direct_api_bounds() -> None:
    service, _, _ = build([course("1")])
    snap = service.get_snapshot(provider_order=True)
    with pytest.raises(ValueError):
        grades_overview_json(snap, items_per_course=0)
    with pytest.raises(ValueError):
        assignments_dashboard_json(snap, limit=501)
    with pytest.raises(ValueError):
        announcements_overview_json(snap, items_per_course=0)


def test_text_matches_contract() -> None:
    from d2l_cli.text_search import text_matches

    assert text_matches(None, "anything") and text_matches(None)
    assert text_matches("quiz", None, "Final QUIZ") and not text_matches("quiz", None, "Essay")
    assert not text_matches("quiz")  # a query with no candidate text matches nothing
