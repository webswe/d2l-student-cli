"""Help discoverability and terminal-safe calendar output. Fictional data only."""

from __future__ import annotations

import re

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.models.calendar import CalendarEvent

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(text: str) -> str:
    return " ".join(_ANSI.sub("", text).replace("|", " ").split())


def test_root_help_documents_start_exit_codes_and_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")
    result = CliRunner().invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    text = _plain(result.stdout)
    for needle in (
        "Getting started",
        "d2l auth login",
        "Exit codes",
        "partial result also exits 0",
        "stdout carries only JSON",
        "not verified provider totals",
        "grades are never calculated",
    ):
        assert needle in text, needle
    assert "\x1b" not in result.stdout


def test_help_does_not_touch_credentials_or_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("boundary touched")

    monkeypatch.setattr(cli, "_load_cli_config", boom)
    monkeypatch.setattr(cli, "_build_auth_service", boom)
    assert CliRunner().invoke(cli.app, ["--help"]).exit_code == 0


def _event(course_code: str | None) -> CalendarEvent:
    return CalendarEvent(
        event_id="1",
        course_id="42",
        course_name=None,
        course_code=course_code,
        title="Fictional exam",
        description=None,
        all_day=True,
        start_utc=None,
        end_utc=None,
        start_day="2026-12-01",
        end_day="2026-12-02",
        recurring=False,
        occurrence_id=None,
        occurrences_expanded=False,
        event_type=None,
        associated_entity=None,
        view_reference=None,
    )


def test_calendar_course_label_strips_terminal_controls() -> None:
    line = cli._calendar_event_line(_event("BIO\x1b]0;pwn\x07\x1b[31m-101"))
    assert "\x1b" not in line and "\x07" not in line
    assert "BIO" in line and "Fictional exam" in line


def test_calendar_falls_back_to_course_id() -> None:
    assert "\t42\t" in cli._calendar_event_line(_event(None))


@pytest.mark.parametrize(
    "label",
    [
        "BIO\x1b[31m101",
        "BIO\x1b]8;;http://evil.example\x07link\x1b]8;;\x07",
        "BIO\r\n101\t\x00\x7f",
        "<img src=x onerror=alert(1)>",
        "BIO\u202e101\u200b\u2066x",
        "́" * 50 + "X",
        "C" * 5000,
    ],
)
def test_hostile_calendar_labels_are_one_line_and_control_free(label: str) -> None:
    line = cli._calendar_event_line(_event(label))
    assert line.count("\n") == 0 and "\r" not in line
    assert not any(ord(c) < 32 and c != "\t" for c in line)
    assert "\x7f" not in line and "\u202e" not in line and "\u2066" not in line
    assert "evil.example" not in line or "\x1b" not in line
    assert len(line) < 2000
