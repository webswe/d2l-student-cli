"""Empty states in the cross-course views must never turn a failed read into 'nothing found'."""

from __future__ import annotations

import json

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import ProviderEndpointChangedError
from tests.test_academic_views_cli import Auth, Reader, build, course, grade, run

BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    service, _, rdr = build([course("1", "ART100"), course("2", "BIO200")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return rdr


def test_dashboard_with_a_failed_course_does_not_say_nothing_was_found(reader: Reader) -> None:
    reader.assignments["1"] = BROKEN
    code, out, err = run("assignments", "dashboard")
    assert code == 0 and "ART100: read failed" in out
    assert "No assignments to show." not in out
    assert "No assignments to show from the 1 course(s) that were read" in out
    assert "1 course(s) failed to read" in out and "not a complete answer" in out
    assert "secret" not in out + err and "private.example" not in out + err


def test_dashboard_with_every_course_failed_says_so(reader: Reader) -> None:
    reader.assignments["1"] = BROKEN
    reader.assignments["2"] = BROKEN
    code, out, _ = run("assignments", "dashboard")
    assert code == 1
    assert "No assignments to show." not in out
    assert "No assignments to show from the 0 course(s) that were read" in out
    assert "2 course(s) failed to read" in out


def test_dashboard_with_all_reads_ok_and_nothing_to_show_keeps_the_plain_message(
    reader: Reader,
) -> None:
    code, out, _ = run("assignments", "dashboard")
    assert code == 0
    assert "No assignments to show." in out and "failed to read" not in out


def test_dashboard_markdown_gets_the_same_qualification(reader: Reader) -> None:
    reader.assignments["1"] = BROKEN
    code, out, _ = run("assignments", "dashboard", "--format", "markdown")
    assert code == 0
    assert "No assignments to show." not in out and "failed to read" in out


def test_dashboard_with_items_from_the_surviving_course_has_no_empty_notice(
    reader: Reader,
) -> None:
    from datetime import datetime

    from d2l_cli.models.assignment import Assignment

    reader.assignments["1"] = BROKEN
    reader.assignments["2"] = (Assignment("20", "2", "Essay", None, None, datetime(2026, 12, 1)),)
    code, out, _ = run("assignments", "dashboard")
    assert code == 0 and "Essay" in out
    assert "No assignments to show" not in out and "failed to read" not in out


def test_json_contract_is_unchanged_by_the_text_fix(reader: Reader) -> None:
    reader.assignments["1"] = BROKEN
    code, out, _ = run("assignments", "dashboard", "--json")
    payload = json.loads(out)
    assert code == 0 and payload["partial"] is True and payload["items"] == []
    assert "note" not in payload and "empty_notice" not in payload


def test_other_views_already_mark_failed_courses_individually(reader: Reader) -> None:
    reader.grades["1"] = BROKEN
    reader.grades["2"] = (grade("2", "Quiz", "A"),)
    _, out, _ = run("grades", "overview")
    assert "read failed" in out and "not the same as empty" in out and "Quiz" in out


# The human-readable improvements above must not leak into the machine contract.
_ENVELOPE_KEYS = {
    ("grades", "overview"): (
        {
            "course_count", "courses", "generated_at", "item_identity", "kind",
            "official_final_grade_calculated", "partial", "provider_totals_verified",
            "schema_version",
        },
        {"course", "grade_item_count", "grade_items", "source"},
    ),
    ("assignments", "dashboard"): (
        {
            "course_count", "courses", "due_date_filter", "due_date_note", "generated_at", "items",
            "kind", "observed_assignment_count", "partial", "provider_totals_verified",
            "returned_item_count", "schema_version", "sort",
        },
        {"assignment_count", "course", "observed_row_count", "page_size_ceiling", "source"},
    ),
    ("announcements", "overview"): (
        {
            "chronological_order_verified", "course_count", "courses", "generated_at",
            "items_per_course_limit", "kind", "ordering", "partial", "provider_totals_verified",
            "schema_version",
        },
        {
            "announcements", "course", "observed_announcement_count", "omitted_by_item_limit",
            "source",
        },
    ),
    ("student", "overview"): (
        {
            "counts_are_observed_only", "course_count", "courses", "generated_at", "kind",
            "partial", "provider_totals_verified", "schema_version", "sources", "totals",
        },
        {
            "course", "observed_announcement_count", "observed_assignment_count",
            "observed_grade_item_count", "recognized_due_date_count", "sources",
        },
    ),
}


@pytest.mark.parametrize("command", list(_ENVELOPE_KEYS))
def test_view_json_envelope_keys_are_frozen(reader: Reader, command: tuple[str, str]) -> None:
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    code, out, err = run(*command, "--json")
    assert code == 0 and err == ""
    payload = json.loads(out)
    top, per_course = _ENVELOPE_KEYS[command]
    assert set(payload) == top
    assert payload["schema_version"] == 1 and payload["provider_totals_verified"] is False
    assert set(payload["courses"][0]) == per_course
