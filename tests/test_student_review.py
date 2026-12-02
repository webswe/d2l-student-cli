"""Synthetic offline academic review and privacy boundaries."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.student_review import ReviewInputError, render_review, review_json

runner = CliRunner()


def state(status: str = "success", completeness: str = "unknown") -> dict[str, Any]:
    return {
        "status": status,
        "completeness": completeness if status == "success" else None,
        "error_code": "ReadFailed" if status == "failed" else None,
    }


def course(cid: str = "1") -> dict[str, Any]:
    return {
        "course": {"id": cid, "code": f"FIC{cid}", "name": f"Fictional {cid}"},
        "sources": {name: state() for name in ("assignments", "grades", "announcements")},
        "assignments": [
            {
                "id": "1",
                "course_id": cid,
                "name": "Same task",
                "due_date": "2027-02-05T09:00:00",
                "submission_status": "Displayed: submitted",
                "score": None,
            },
            {
                "id": "2",
                "course_id": cid,
                "name": "Same task",
                "due_date": None,
                "submission_status": None,
                "score": None,
            },
        ],
        "grade_items": [
            {
                "course_id": cid,
                "label": "Repeated",
                "displayed_grade": "8/10",
                "displayed_points": "8",
                "displayed_weight": None,
            },
            {
                "course_id": cid,
                "label": "Repeated",
                "displayed_grade": "9/10",
                "displayed_points": "9",
                "displayed_weight": None,
            },
        ],
        "announcements": [
            {
                "course_id": cid,
                "announcement_id": "1",
                "title": "Update",
                "body": "SECRET BODY",
                "detail_reference": "https://private.invalid",
            }
        ],
    }


def snapshot(*entries: dict[str, Any], stamp: str = "2027-01-01T00:00:00+00:00") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "generated_at": stamp,
        "requested_sources": ["assignments", "grades", "announcements"],
        "partial": any(s["status"] == "failed" for e in entries for s in e["sources"].values()),
        "courses": list(entries),
    }


def write(path: Path, doc: dict[str, Any]) -> Path:
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_one_and_multiple_courses_and_privacy() -> None:
    payload = review_json(snapshot(course("2"), course("1")))
    assert [c["course"]["id"] for c in payload["courses"]] == ["1", "2"]
    assert payload["kind"] == "student_academic_review"
    assert payload["offline"] is True
    assert payload["totals"]["assignments"]["observed"] == 4
    assert payload["courses"][0]["sources"]["grades"]["records"][0]["displayed_grade"] is None
    rendered = render_review(payload)
    assert "SECRET BODY" not in rendered
    assert "Displayed: submitted" in rendered
    assert "date not recognized" in rendered
    assert "same-origin continuity is unverified" in rendered
    assert "8/10" not in rendered
    shown = review_json(snapshot(course()), show_grades=True)
    assert shown["courses"][0]["sources"]["grades"]["records"][0]["displayed_grade"] == "8/10"


def test_selection_coverage_empty_failure_and_limits() -> None:
    first = course("1")
    first["sources"]["grades"] = state("failed")
    first["sources"]["announcements"] = state("not_requested")
    first["announcements"] = []
    second = course("2")
    second["assignments"] = []
    payload = review_json(
        snapshot(first, second),
        course_ids=("1",),
        sources=("assignments", "grades", "announcements"),
        items_per_course=1,
    )
    states = payload["courses"][0]["sources"]
    assert states["assignments"]["observed_count"] == 2
    assert states["assignments"]["omitted_by_limit"] == 1
    assert states["grades"]["observed_count"] is None
    assert states["announcements"]["observed_count"] is None
    assert payload["snapshot"]["saved_course_count"] == 2
    assert payload["incomplete_evidence"]
    assert (
        review_json(snapshot(second))["courses"][0]["sources"]["assignments"]["observed_count"] == 0
    )
    with pytest.raises(ReviewInputError, match="course_not_found"):
        review_json(snapshot(first), course_ids=("99",))
    only = review_json(snapshot(first), sources=("announcements",))
    assert list(only["courses"][0]["sources"]) == ["announcements"]
    assert list(only["totals"]) == ["announcements"]


def test_date_order_and_duplicate_labels() -> None:
    entry = course()
    entry["assignments"][0]["due_date"] = None
    entry["assignments"][1]["due_date"] = "2027-01-01T09:00:00"
    by_course = review_json(snapshot(entry), group_by="course")
    by_date = review_json(snapshot(entry), group_by="date")
    assert [r["id"] for r in by_course["courses"][0]["sources"]["assignments"]["records"]] == [
        "1",
        "2",
    ]
    assert [r["id"] for r in by_date["courses"][0]["sources"]["assignments"]["records"]] == [
        "2",
        "1",
    ]
    grades = by_date["courses"][0]["sources"]["grades"]["records"]
    assert [r["index"] for r in grades] == [0, 1]
    assert [r["label"] for r in grades] == ["Repeated", "Repeated"]
    entry["assignments"][1]["due_date"] = "unparseable date"
    result = review_json(snapshot(entry), group_by="date")
    assert result["courses"][0]["sources"]["assignments"]["records"][1]["due_date"] is None


def test_comparison_change_fields_and_uncertainty() -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    new = copy.deepcopy(old)
    new["generated_at"] = "2027-01-02T00:00:00+00:00"
    entry = new["courses"][0]
    entry["assignments"][0]["name"] = "Updated task"
    entry["assignments"][0]["due_date"] = "2027-02-06T09:00:00"
    entry["assignments"].append(
        {
            "id": "3",
            "course_id": "1",
            "name": "Newly observed",
            "due_date": None,
            "submission_status": None,
            "score": None,
        }
    )
    entry["announcements"].append(
        {
            "course_id": "1",
            "announcement_id": "2",
            "title": "Another",
            "body": "PRIVATE BODY",
            "detail_reference": "/private",
        }
    )
    payload = review_json(new, previous=old)
    changes = payload["comparison"]["changes"]
    assert any(c["status"] == "changed" and "due_date" in c["fields"] for c in changes)
    assert any(c["status"] == "newly_observed" and c["source"] == "assignments" for c in changes)
    assert any(c["status"] == "newly_observed" and c["source"] == "announcements" for c in changes)
    encoded = json.dumps(payload)
    assert "PRIVATE BODY" not in encoded
    assert "SECRET BODY" not in encoded
    assert "/private" not in encoded
    assert payload["comparison"]["same_origin_verified"] is False
    assert "deleted" not in render_review(payload)


def test_comparison_grade_privacy_ambiguity_and_missing_record() -> None:
    old_entry = course()
    old_entry["sources"]["assignments"] = state("success", "below_page_size_boundary")
    old = snapshot(old_entry)
    new = copy.deepcopy(old)
    new["generated_at"] = "2027-01-02T00:00:00+00:00"
    new_entry = new["courses"][0]
    new_entry["assignments"].pop()
    new_entry["grade_items"][0]["displayed_grade"] = "PRIVATE NEW GRADE"
    result = review_json(new, previous=old, show_grades=False)
    changes = result["comparison"]["changes"]
    assert any(c["status"] == "not_observed" and c["source"] == "assignments" for c in changes)
    assert any(c["status"] == "ambiguous" and c["source"] == "grades" for c in changes)
    assert "PRIVATE NEW GRADE" not in json.dumps(result)
    new_entry["grade_items"].pop()
    old_entry["grade_items"].pop()
    new_entry["grade_items"][0]["displayed_grade"] = "PRIVATE NEW GRADE"
    result = review_json(new, previous=old, sources=("grades",))
    assert result["comparison"]["changes"][0]["fields"] == ["displayed_grade"]
    assert "PRIVATE NEW GRADE" not in json.dumps(result)
    assert "8/10" not in json.dumps(result)


def test_old_only_course_and_failed_source() -> None:
    old = snapshot(course("1"), course("2"))
    newer = course("1")
    newer["sources"]["assignments"] = state("failed")
    new = snapshot(newer, stamp="2027-01-02T00:00:00+00:00")
    result = review_json(new, previous=old)
    assert result["comparison"]["summary"]["course_level_differences"] == 1
    assert any(
        c["status"] == "not_observed" and c["source"] is None
        for c in result["comparison"]["changes"]
    )
    assert result["comparison"]["summary"]["incomparable_sources"][0]["reason"] == "source_failed"


@pytest.mark.parametrize("stamp", ["2027-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"])
def test_duplicate_or_reverse_time_rejected(stamp: str) -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    new = snapshot(course(), stamp=stamp)
    with pytest.raises(ReviewInputError, match="snapshots_not_chronological"):
        review_json(new, previous=old)


def test_invalid_single_capture_time_and_saved_error_code() -> None:
    with pytest.raises(ReviewInputError, match="invalid_timestamp"):
        review_json(snapshot(course(), stamp="C:/private/snapshot.json"))
    entry = course()
    entry["sources"]["grades"] = {
        "status": "failed",
        "completeness": None,
        "error_code": "C:/private/error.txt",
    }
    payload = review_json(snapshot(entry))
    assert payload["courses"][0]["sources"]["grades"]["error_code"] == "invalid_saved_error_code"
    assert "C:/private" not in json.dumps(payload)


def test_cli_offline_json_and_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(tmp_path / "current.json", snapshot(course()))
    before = path.read_bytes(), path.stat().st_mtime_ns
    monkeypatch.setattr(cli, "_load_cli_config", lambda: pytest.fail("configuration touched"))
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: pytest.fail("authentication touched"))
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: pytest.fail("provider touched"))
    result = runner.invoke(cli.app, ["student", "review", str(path), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["kind"] == "student_academic_review"
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    output = tmp_path / "review.md"
    result = runner.invoke(
        cli.app, ["student", "review", str(path), "--format", "markdown", "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    assert output.read_text(encoding="utf-8").startswith("# Offline student academic review")
    again = runner.invoke(
        cli.app, ["student", "review", str(path), "--format", "markdown", "--output", str(output)]
    )
    assert again.exit_code != 0
    assert output.read_text(encoding="utf-8").startswith("# Offline student academic review")


@pytest.mark.parametrize("bad", ["{broken", "\xff", "{}"])
def test_invalid_snapshot_has_safe_error(tmp_path: Path, bad: str) -> None:
    path = tmp_path / "private-name.json"
    if bad == "\xff":
        path.write_bytes(b"\xff")
    else:
        path.write_text(bad, encoding="utf-8")
    result = runner.invoke(cli.app, ["student", "review", str(path), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "private-name" not in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "bogus"],
        ["--course", "name"],
        ["--items-per-course", "0"],
        ["--group-by", "bogus"],
        ["--json", "--format", "markdown"],
    ],
)
def test_invalid_options_before_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.setattr(cli, "load_snapshot_document", lambda _: pytest.fail("file read"))
    result = runner.invoke(cli.app, ["student", "review", str(tmp_path / "missing.json"), *args])
    assert result.exit_code == 2


def test_hostile_text_inert_and_markdown() -> None:
    entry = course()
    entry["course"]["code"] = "<script>\x1b[31m https://evil.invalid"
    entry["assignments"][0]["name"] = "[click](javascript:alert(1)) https://evil.invalid"
    payload = review_json(snapshot(entry), group_by="date")
    text = render_review(payload)
    markdown = render_review(payload, markdown=True)
    assert "\x1b" not in text + markdown
    assert "https://evil.invalid" not in json.dumps(payload)
    assert "<script>" not in markdown
    assert "javascript:alert" not in markdown
    assert "\\[" in markdown
