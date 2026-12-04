"""Fictional saved-file regressions for entity compatibility boundaries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.snapshot_compare import MAX_COURSES, MAX_RECORDS, load_snapshot_document
from tests.test_student_review import course, snapshot, state, write

runner = CliRunner()


def invoke(path: Path, command: str, *args: str) -> object:
    return runner.invoke(cli.app, ["student", command, str(path), *args, "--json"])


@pytest.mark.parametrize(
    ("source", "expected_coverage", "expected_error"),
    [
        ({"status": "success"}, None, None),
        ({"status": "failed"}, None, "invalid_saved_error_code"),
        (
            {"status": "failed", "completeness": "unknown", "error_code": "bad/path"},
            None,
            "invalid_saved_error_code",
        ),
        ({"status": "not_requested"}, None, None),
        ({"status": "success", "completeness": "unsupported"}, None, None),
        (
            {"status": "success", "completeness": "potentially_truncated"},
            "potentially_truncated",
            None,
        ),
    ],
)
def test_optional_source_metadata_through_cli(
    tmp_path: Path,
    source: dict[str, str],
    expected_coverage: str | None,
    expected_error: str | None,
) -> None:
    entry = course()
    entry["sources"]["assignments"] = source
    if source["status"] != "success":
        entry["assignments"] = []
    path = write(tmp_path / "fictional.json", snapshot(entry))
    load_snapshot_document(path)
    search = invoke(path, "search", "--query", "task")
    lookup = invoke(path, "lookup", "--course", "1", "--assignment", "1")
    assert search.exit_code == lookup.exit_code == 0, (search.output, lookup.output)
    evidence = json.loads(search.stdout)["source_evidence"][0]["assignments"]
    observed = json.loads(lookup.stdout)["assignment_source"]
    for item in (evidence, observed):
        assert item["completeness"] == expected_coverage
        assert item["error_code"] == expected_error
        assert item["observed_count"] == (2 if source["status"] == "success" else None)
    assert json.loads(search.stdout)["unknown_evidence"] is True
    assert "bad/path" not in search.output + lookup.output


def test_maximum_search_population_is_reachable_through_cli(tmp_path: Path) -> None:
    entries = []
    for n in range(MAX_COURSES):
        entry = course(str(n + 1))
        entry["course"].update(code="x", name="x")
        entry["sources"] = {key: state("success") for key in entry["sources"]}
        entry["assignments"] = [
            {"id": str(i), "name": "x"} for i in range(MAX_RECORDS // MAX_COURSES)
        ]
        entry["grade_items"] = []
        entry["announcements"] = []
        entries.append(entry)
    path = write(tmp_path / "boundary.json", snapshot(*entries))
    assert path.stat().st_size < 5 * 1024 * 1024
    load_snapshot_document(path)
    cases = [
        ("assignment", 1, 49_999, 50_000, 1, False),
        ("assignment", 100, 49_900, 50_000, 100, False),
        ("assignment", 1, 50_099, 50_000, 0, False),
        ("all", 1, 50_000, 50_100, 1, True),
        ("all", 1, 50_099, 50_100, 1, False),
        ("all", 100, 50_000, 50_100, 100, False),
    ]
    for kind, limit, offset, total, returned, more in cases:
        result = invoke(
            path,
            "search",
            "--query",
            "x",
            "--kind",
            kind,
            "--limit",
            str(limit),
            "--offset",
            str(offset),
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert (payload["matching_count"], payload["returned_count"], payload["has_more"]) == (
            total,
            returned,
            more,
        )
        if more:
            assert offset + returned <= 50_099
    invalid = invoke(path, "search", "--query", "x", "--offset", "50100")
    assert invalid.exit_code == 2 and invalid.stdout == ""


@pytest.mark.parametrize(
    "identifier", ["1", "001", "letters", "9" * 33, "\x1b[31mBAD", "x" * 100_000]
)
def test_assignment_identifier_policy_through_cli(tmp_path: Path, identifier: str) -> None:
    entry = course()
    entry["assignments"] = [{"id": identifier, "name": "target"}]
    path = write(tmp_path / "fictional.json", snapshot(entry))
    load_snapshot_document(path)
    search = invoke(path, "search", "--query", "target")
    if identifier.isascii() and identifier.isdecimal() and len(identifier) <= 32:
        assert search.exit_code == 0, search.output
        assert json.loads(search.stdout)["items"][0]["assignment"]["id"] == identifier
        lookup = invoke(path, "lookup", "--course", "1", "--assignment", identifier)
        assert lookup.exit_code == 0
        assert json.loads(lookup.stdout)["record"]["id"] == identifier
    else:
        assert search.exit_code == 1 and search.stdout == ""
        assert "unsupported_assignment_id" in search.stderr
        assert identifier not in search.output
        assert len(search.output) < 500
        lookup = invoke(path, "lookup", "--course", "1", "--assignment", identifier)
        assert lookup.exit_code == 2 and lookup.stdout == ""


def test_duplicate_and_oversized_course_identity_through_cli(tmp_path: Path) -> None:
    duplicate = course()
    duplicate["assignments"][1]["id"] = "1"
    path = write(tmp_path / "duplicate.json", snapshot(duplicate))
    result = invoke(path, "search", "--query", "task")
    assert result.exit_code == 0
    assert all(
        item["assignment"]["identity_ambiguous"] for item in json.loads(result.stdout)["items"]
    )
    lookup = invoke(path, "lookup", "--course", "1", "--assignment", "1")
    assert json.loads(lookup.stdout)["status"] == "ambiguous_identity"

    oversized = course("9" * 100_000)
    oversized["assignments"] = []
    path = write(tmp_path / "oversized.json", snapshot(oversized))
    load_snapshot_document(path)
    result = invoke(path, "search", "--query", "fictional", "--kind", "course")
    assert result.exit_code == 1 and result.stdout == ""
    assert "unsupported_course_id" in result.stderr and len(result.output) < 500
