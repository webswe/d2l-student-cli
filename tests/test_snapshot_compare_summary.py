"""`snapshot compare --summary`: concise digest of an existing comparison, offline only."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.snapshot_compare import (
    SUMMARY_COURSE_LIMIT,
    compare_snapshots,
    render_summary_text,
    summarize_comparison,
)
from tests.test_snapshot_compare import (
    BOUNDARY,
    assignment,
    course_entry,
    grade_row,
    notice,
    snapshot,
    src,
    write,
)

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character


def digest(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    return summarize_comparison(compare_snapshots(old, new))


def text(old: dict[str, Any], new: dict[str, Any]) -> str:
    return render_summary_text(compare_snapshots(old, new))


# ------------------------------------------------------------------ outcomes


def test_identical_snapshots_report_zero_differences_without_claiming_certainty() -> None:
    doc = snapshot(course_entry(assignments=[assignment("1", "HW")]))
    result = digest(doc, doc)
    assert result["differences_observed"] == 0 and result["courses_affected"] == []
    out = text(doc, doc)
    assert "Differences observed: 0 in the sources that could be compared." in out
    assert "not a verified provider history" in out


def test_newly_observed_assignment_is_counted_by_source() -> None:
    old = snapshot(course_entry(assignments=[assignment("1", "HW1")]))
    new = snapshot(course_entry(assignments=[assignment("1", "HW1"), assignment("2", "HW2")]))
    result = digest(old, new)
    assert result["by_source"]["assignments"]["newly_observed"] == 1
    assert result["courses_affected"] == ["1 FIC1"]
    out = text(old, new)
    assert "Differences observed: 1 (changed 0, newly observed 1, not observed in newer 0)." in out
    assert "  assignments: 1 newly observed" in out


def test_modified_assignment_and_displayed_grade_change() -> None:
    old = snapshot(
        course_entry(
            assignments=[assignment("1", "HW", "2026-02-01T09:00:00")],
            grades=[grade_row("Quiz", "7/10")],
        )
    )
    new = snapshot(
        course_entry(
            assignments=[assignment("1", "HW", "2026-02-02T09:00:00")],
            grades=[grade_row("Quiz", "8/10")],
        )
    )
    result = digest(old, new)
    assert result["by_source"]["assignments"]["changed"] == 1
    assert result["by_source"]["grades"]["changed"] == 1
    out = text(old, new)
    assert "Displayed grade strings are not official grade calculations" in out
    assert "8/10" not in out and "7/10" not in out  # the digest never repeats record values


def test_newly_observed_announcement() -> None:
    old = snapshot(course_entry())
    new = snapshot(course_entry(notices=[notice("5", "Welcome")]))
    assert digest(old, new)["by_source"]["announcements"]["newly_observed"] == 1


def test_duplicate_grade_labels_are_ambiguous_not_compared() -> None:
    old = snapshot(course_entry(grades=[grade_row("Quiz", "1"), grade_row("Quiz", "2")]))
    new = snapshot(course_entry(grades=[grade_row("Quiz", "3"), grade_row("Quiz", "4")]))
    result = digest(old, new)
    assert result["by_status"]["ambiguous"] == 2 - 1  # one identity, reported once
    assert result["by_source"]["grades"]["changed"] == 0
    out = text(old, new)
    assert "Ambiguous (repeated identity, not compared by value): 1." in out
    assert result["contains_uncertainty"] is True


def test_failed_source_is_incomparable_not_empty() -> None:
    old = snapshot(course_entry(assignments=[assignment("1", "HW")]))
    new = snapshot(course_entry(states={"assignments": src("failed")}))
    result = digest(old, new)
    assert result["incomparable_sources"] == [
        {"course": "1 FIC1", "source": "assignments", "reason": "source_failed"}
    ]
    assert result["by_status"]["not_observed"] == 0  # a failed read is not a disappearance
    out = text(old, new)
    assert "Could not be compared (1 source comparison(s)):" in out
    assert "1 FIC1 assignments: source_failed" in out
    assert "Uncertainty: yes" in out


def test_both_exports_with_failed_sources() -> None:
    failed = {"assignments": src("failed"), "grades": src("failed"), "announcements": src("failed")}
    doc = snapshot(course_entry(states=failed))
    result = digest(doc, doc)
    assert len(result["incomparable_sources"]) == 3 and result["differences_observed"] == 0
    assert "Differences observed: 0 in the sources that could be compared." in text(doc, doc)


def test_missing_record_is_not_observed_only_with_boundary_evidence() -> None:
    proven = {"assignments": src(completeness=BOUNDARY)}
    old = snapshot(course_entry(assignments=[assignment("1", "HW")], states=proven))
    new = snapshot(course_entry(states=proven))
    assert digest(old, new)["by_status"]["not_observed"] == 1
    unproven_old = snapshot(course_entry(assignments=[assignment("1", "HW")]))
    unproven_new = snapshot(course_entry())
    result = digest(unproven_old, unproven_new)
    assert result["by_status"]["not_observed"] == 0
    assert result["by_status"]["unknown_due_to_incomplete_source"] == 1
    assert result["contains_uncertainty"] is True
    out = text(unproven_old, unproven_new)
    assert "not provably removed" in out and "not proof it was deleted" in out
    assert "Differences observed: 0" in out  # an unproven disappearance is not a difference


def test_missing_course_is_a_course_level_difference_with_a_caveat() -> None:
    old = snapshot(course_entry("1"), course_entry("2"))
    new = snapshot(course_entry("1"))
    result = digest(old, new)
    assert result["course_level_differences"] == 1 and result["courses_affected"] == ["2 FIC2"]
    assert "course-level 1" in text(old, new)


def test_unrequested_sources_are_listed_as_incomparable() -> None:
    states = {"grades": src("not_requested")}
    doc = snapshot(course_entry(states=states))
    result = digest(doc, doc)
    assert result["incomparable_sources"][0]["reason"] == "source_not_requested_in_both_exports"


# ------------------------------------------------------------------ bounds and safety


def test_course_list_is_bounded_and_ordering_is_stable() -> None:
    old = snapshot(*[course_entry(str(n)) for n in range(1, 61)])
    new = snapshot(
        *[
            course_entry(str(n), assignments=[assignment("1", "X", cid=str(n))])
            for n in range(1, 61)
        ]
    )
    out = text(old, new)
    assert "Courses affected (60): " in out and ", and 40 more" in out
    assert out == text(old, new)
    assert digest(old, new)["courses_affected"] == sorted(
        digest(old, new)["courses_affected"], key=lambda label: label.split()[0]
    )
    assert SUMMARY_COURSE_LIMIT == 20


def test_hostile_course_text_is_inert_in_the_summary() -> None:
    entry = course_entry("1")
    entry["course"]["code"] = f"X{RLO}\x1b[31m"
    old = snapshot(entry)
    new_entry = course_entry("1", assignments=[assignment("1", "HW")])
    new_entry["course"]["code"] = f"X{RLO}\x1b[31m"
    out = text(old, snapshot(new_entry))
    assert RLO not in out and "\x1b" not in out


# ------------------------------------------------------------------ CLI contract


def files(tmp_path: Path, old: dict[str, Any], new: dict[str, Any]) -> tuple[Path, Path]:
    return write(tmp_path / "old.json", old), write(tmp_path / "new.json", new)


def test_default_and_json_outputs_are_unchanged_by_the_option(tmp_path: Path) -> None:
    old, new = files(
        tmp_path,
        snapshot(course_entry(assignments=[assignment("1", "HW")])),
        snapshot(course_entry(assignments=[assignment("1", "HW"), assignment("2", "HW2")])),
    )
    default = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new)])
    assert default.exit_code == 0 and default.stdout.startswith("Snapshot comparison (offline")
    payload = json.loads(
        runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--json"]).stdout
    )
    assert payload["kind"] == "snapshot_comparison" and "summary" in payload
    summary = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--summary"])
    assert summary.exit_code == 0
    assert summary.stdout.startswith("Snapshot comparison summary (offline")
    assert len(summary.stdout.splitlines()) < len(default.stdout.splitlines()) + 5


def test_summary_with_json_is_a_usage_error_before_any_file_is_read(tmp_path: Path) -> None:
    result = runner.invoke(
        cli.app,
        ["snapshot", "compare", str(tmp_path / "x"), str(tmp_path / "y"), "--summary", "--json"],
    )
    assert result.exit_code == 2 and "cannot be combined" in result.stderr


def test_summary_is_offline_credential_free_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = snapshot(course_entry(assignments=[assignment("1", "HW")]))
    old, new = files(tmp_path, doc, doc)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}

    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("network, credentials or browser must not be touched")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    for name in ("_load_cli_config", "_build_auth_service", "_build_snapshot_service"):
        monkeypatch.setattr(cli, name, forbidden)
    result = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--summary"])
    assert result.exit_code == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before  # sources untouched
    assert sorted(p.name for p in tmp_path.iterdir()) == ["new.json", "old.json"]


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"not json", "invalid_json"),
        (b"[]", "invalid_snapshot"),
        (b"\xff\xfe\x00", "invalid_encoding"),
    ],
)
def test_malformed_files_fail_with_a_fixed_code_and_no_content(
    tmp_path: Path, payload: bytes, code: str
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_bytes(payload)
    good = write(tmp_path / "good.json", snapshot(course_entry()))
    result = runner.invoke(cli.app, ["snapshot", "compare", str(bad), str(good), "--summary"])
    assert result.exit_code == 1
    assert result.stdout == "" and "cannot compare:" in result.stderr
    assert str(tmp_path) not in result.stderr and "not json" not in result.stderr


def test_oversized_file_is_rejected(tmp_path: Path) -> None:
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    good = write(tmp_path / "good.json", snapshot(course_entry()))
    result = runner.invoke(cli.app, ["snapshot", "compare", str(big), str(good), "--summary"])
    assert result.exit_code == 1 and "cannot compare:" in result.stderr


def test_unsupported_schema_version_is_rejected(tmp_path: Path) -> None:
    doc = snapshot(course_entry())
    doc["schema_version"] = 2
    old = write(tmp_path / "old.json", doc)
    new = write(tmp_path / "new.json", snapshot(course_entry()))
    result = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--summary"])
    assert result.exit_code == 1 and "cannot compare:" in result.stderr
