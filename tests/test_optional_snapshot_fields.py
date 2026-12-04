"""Accepted fictional snapshot v1 omissions must remain safe through every offline CLI reader."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.snapshot_compare import load_snapshot_document
from tests.test_student_review import course, snapshot, write

runner = CliRunner()


def _commands(path: Path, old: Path) -> tuple[list[str], ...]:
    return (
        ["snapshot", "inspect", str(path), "--json"],
        ["snapshot", "compare", str(old), str(path), "--json"],
        ["student", "review", str(path), "--json"],
        ["student", "situation", str(path), "--json"],
        ["student", "search", str(path), "--query", "Same task", "--json"],
        ["student", "lookup", str(path), "--course", "1", "--assignment", "1", "--json"],
    )


def test_accepted_optional_assignment_omissions_through_all_cli_readers(tmp_path: Path) -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    current = copy.deepcopy(old)
    current["generated_at"] = "2027-01-02T00:00:00+00:00"
    for row in current["courses"][0]["assignments"]:
        for field in ("submission_status", "score", "due_date"):
            row.pop(field)
    old_path = write(tmp_path / "fictional-old.json", old)
    path = write(tmp_path / "fictional-current.json", current)
    load_snapshot_document(path)
    for command in _commands(path, old_path):
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 0, (command[:2], type(result.exception).__name__)
        assert json.loads(result.stdout)["schema_version"] == 1
    compared = runner.invoke(
        cli.app, ["student", "situation", str(path), "--previous", str(old_path), "--json"]
    )
    assert compared.exit_code == 0, type(compared.exception).__name__


def test_accepted_optional_grade_and_announcement_omissions_through_cli(tmp_path: Path) -> None:
    entry = course()
    for grade in entry["grade_items"]:
        for field in ("displayed_grade", "displayed_points", "displayed_weight"):
            grade.pop(field, None)
    entry["announcements"][0].pop("body")
    for source in entry["sources"].values():
        source.pop("completeness", None)
        source.pop("error_code", None)
    path = write(tmp_path / "fictional.json", snapshot(entry))
    load_snapshot_document(path)
    for command in _commands(path, path):
        if command[:2] == ["snapshot", "compare"]:
            continue
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 0, (command[:2], type(result.exception).__name__)
    shown = runner.invoke(cli.app, ["student", "situation", str(path), "--show-grades", "--json"])
    assert shown.exit_code == 0, type(shown.exception).__name__


@pytest.mark.parametrize("field", ["due_date", "submission_status"])
def test_each_optional_assignment_field_is_safe_by_itself(tmp_path: Path, field: str) -> None:
    entry = course()
    entry["assignments"][0].pop(field)
    path = write(tmp_path / f"fictional-{field}.json", snapshot(entry))
    load_snapshot_document(path)
    result = runner.invoke(cli.app, ["student", "situation", str(path), "--json"])
    assert result.exit_code == 0, type(result.exception).__name__


def test_failed_source_without_optional_metadata_through_cli(tmp_path: Path) -> None:
    entry = course()
    entry["assignments"] = []
    entry["sources"]["assignments"] = {"status": "failed"}
    path = write(tmp_path / "fictional-failed.json", snapshot(entry))
    load_snapshot_document(path)
    for command in _commands(path, path):
        if command[:2] == ["snapshot", "compare"]:
            continue
        result = runner.invoke(cli.app, command)
        assert result.exit_code == 0, (command[:2], type(result.exception).__name__)
