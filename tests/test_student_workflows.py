"""Synthetic packet, readiness, and offline CLI boundaries."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.student_review import ReviewInputError
from d2l_cli.student_workflows import packet_json, render_packet, workflow_json
from tests.test_student_review import course, snapshot, state, write

runner = CliRunner()


def test_packet_sections_privacy_and_history() -> None:
    first = course("2")
    second = course("1")
    second["assignments"][0]["due_date"] = "unrecognized date"
    second["grade_items"][0]["displayed_grade"] = "SECRET GRADE"
    old = snapshot(first, second)
    new = copy.deepcopy(old)
    new["generated_at"] = "2027-01-02T00:00:00+00:00"
    new["courses"][1]["assignments"][1]["name"] = "Changed task"
    result = packet_json(new, previous=old, items_per_course=1)
    assert result["kind"] == "student_academic_packet"
    assert result["schema_version"] == 1
    assert result["offline"] is True
    assert [x["course"]["id"] for x in result["course_overview"]] == ["1", "2"]
    assert result["totals"]["assignments"]["omitted_by_limit"] == 2
    assert "unrecognized date" in render_packet(result)
    assert "SECRET GRADE" not in json.dumps(result)
    assert "SECRET BODY" not in json.dumps(result)
    assert result["comparison"]["changes"]
    assert "SECRET GRADE" in json.dumps(packet_json(new, show_grades=True))
    markdown = render_packet(result, markdown=True)
    assert "# Academic packet" in markdown


def test_readiness_distinguishes_empty_failed_and_unrequested() -> None:
    entry = course()
    entry["assignments"] = []
    entry["sources"]["grades"] = state("failed")
    entry["sources"]["announcements"] = state("not_requested")
    entry["announcements"] = []
    result = workflow_json(snapshot(entry))
    assert result["readiness"]["assignments"]["state"] == "empty_observation"
    assert result["readiness"]["assignments"]["observed_count"] == 0
    assert result["readiness"]["grades"]["state"] == "failed"
    assert result["readiness"]["grades"]["observed_count"] is None
    assert result["readiness"]["grades"]["partial"] is True
    assert result["readiness"]["announcements"]["state"] == "not_requested"
    assert result["historical"]["state"] == "previous_required"
    assert all("C:\\" not in command for command in result["suggested_commands"])


def test_no_courses_has_no_packet_recommendation() -> None:
    result = workflow_json(snapshot())
    assert result["readiness"]["assignments"]["state"] == "no_courses"
    assert "d2l student packet CURRENT.json" not in result["suggested_commands"]


def test_cli_offline_and_explicit_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(tmp_path / "current.json", snapshot(course()))
    original = path.read_bytes()

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("offline command reached live service")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    monkeypatch.setattr(cli, "_build_snapshot_service", forbidden)
    for command in ("packet", "workflow"):
        result = runner.invoke(cli.app, ["student", command, str(path), "--json"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["offline"] is True
        assert result.stderr == ""
        assert path.read_bytes() == original
    output = tmp_path / "packet.md"
    result = runner.invoke(
        cli.app, ["student", "packet", str(path), "--format", "markdown", "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    assert result.stdout == ""
    assert output.read_text(encoding="utf-8").startswith("# Academic packet")
    assert "academic records" in result.stderr
    again = runner.invoke(
        cli.app, ["student", "packet", str(path), "--format", "markdown", "--output", str(output)]
    )
    assert again.exit_code == 2
    assert result.stdout == ""


@pytest.mark.parametrize("command", ["packet", "workflow"])
def test_invalid_input_and_format_are_bounded(tmp_path: Path, command: str) -> None:
    bad = tmp_path / "private-path.json"
    bad.write_text("{bad", encoding="utf-8")
    result = runner.invoke(cli.app, ["student", command, str(bad), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "private-path" not in result.stderr
    result = runner.invoke(cli.app, ["student", command, str(bad), "--format", "html"])
    assert result.exit_code == 2
    assert "private-path" not in result.stderr


def test_packet_and_workflow_help() -> None:
    for command in ("packet", "workflow"):
        result = runner.invoke(cli.app, ["student", command, "--help"])
        assert result.exit_code == 0
        assert "--previous" in result.stdout
        assert "--output" in result.stdout


@pytest.mark.parametrize("builder", [packet_json, workflow_json])
@pytest.mark.parametrize("stamp", ["2027-01-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00"])
def test_chronology_is_strict(builder: object, stamp: str) -> None:
    old = snapshot(course())
    current = snapshot(course(), stamp=stamp)
    with pytest.raises(ReviewInputError, match="snapshots_not_chronological"):
        builder(current, previous=old)  # type: ignore[operator]


def test_packet_inert_academic_text_and_selection() -> None:
    entry = course()
    entry["course"]["code"] = "<script>FIC</script>"
    entry["assignments"][0]["name"] = "[click](https://private.invalid)\x1b[31m"
    entry["grade_items"][0]["label"] = "<img src=x>"
    result = packet_json(snapshot(entry), sources=("assignments", "grades"), items_per_course=1)
    assert list(result["sections"]) == ["assignments", "grades"]
    assert result["totals"]["grades"]["omitted_by_limit"] == 1
    md = render_packet(result, markdown=True)
    assert "<script>" not in md
    assert "<img" not in md
    assert "https://private.invalid" not in md
    assert "\x1b" not in md
