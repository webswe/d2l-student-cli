"""Fictional assistant-consumer observations from explicit saved snapshots."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.student_review import ReviewInputError
from d2l_cli.student_situation import render_situation, situation_json
from tests.test_student_review import course, snapshot, state, write

runner = CliRunner()


def test_date_bounds_are_explicit_and_grade_and_body_values_remain_private() -> None:
    first = course("101")
    first["assignments"][0]["due_date"] = "2027-02-05T09:00:00"
    first["assignments"][1]["due_date"] = None
    first["grade_items"][0]["displayed_grade"] = "PRIVATE GRADE"
    first["announcements"][0]["body"] = "PRIVATE BODY"
    result = situation_json(snapshot(first), due_from="2027-02-05", due_to="2027-02-05")
    assert result["kind"] == "student_academic_situation"
    assert result["schema_version"] == 1
    assert result["offline"] is True
    assert result["records"]["assignments"]["matching_count"] == 1
    assert result["records"]["assignments"]["items"][0]["id"] == "1"
    assert result["records"]["assignments"]["items"][0]["displayed_calendar_date"] == "2027-02-05"
    assert result["due_date_counts"]["missing"] == 1
    assert result["observed_counts"]["assignments"] == 2
    assert result["provider_totals_verified"] is False
    assert result["academic_completion_verified"] is False
    assert "PRIVATE GRADE" not in json.dumps(result)
    assert "PRIVATE BODY" not in json.dumps(result)
    shown = situation_json(snapshot(first), show_grades=True)
    assert "PRIVATE GRADE" in json.dumps(shown)
    assert "PRIVATE BODY" not in json.dumps(shown)
    assert "PRIVATE GRADE" not in render_situation(result)
    assert "PRIVATE GRADE" in render_situation(shown)


def test_missing_unrecognized_and_failed_sources_are_distinct() -> None:
    first = course("1")
    first["assignments"][0]["due_date"] = "hostile date"
    first["assignments"][1]["due_date"] = None
    second = course("2")
    second["sources"]["assignments"] = state("failed")
    second["assignments"] = []
    second["sources"]["announcements"] = state("not_requested")
    second["announcements"] = []
    result = situation_json(snapshot(first, second), due_kind="unrecognized")
    assert result["due_date_counts"] == {"recognized_naive": 0, "missing": 1, "unrecognized": 1}
    assert result["records"]["assignments"]["matching_count"] == 2
    assert {a["due_date_status"] for a in result["records"]["assignments"]["items"]} == {
        "missing",
        "unrecognized",
    }
    assert result["sources"][1]["sources"]["assignments"]["status"] == "failed"
    assert result["sources"][1]["sources"]["assignments"]["observed_count"] is None
    assert result["sources"][1]["sources"]["announcements"]["status"] == "not_requested"
    assert result["incomplete_evidence"] is True


def test_aware_provider_timestamp_is_not_silently_given_a_calendar_timezone() -> None:
    first = course()
    first["assignments"][0]["due_date"] = "2027-02-05T09:00:00+00:00"
    result = situation_json(snapshot(first), due_kind="unrecognized")
    assert result["records"]["assignments"]["matching_count"] == 2
    assert result["due_date_counts"]["unrecognized"] == 1
    assert result["records"]["assignments"]["items"][0]["displayed_calendar_date"] is None


def test_comparison_reuses_value_free_events_and_stable_pair_ids() -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    old["courses"][0]["grade_items"][0]["label"] = "Unique practice grade"
    current = copy.deepcopy(old)
    current["generated_at"] = "2027-01-02T00:00:00+00:00"
    current["courses"][0]["assignments"][0]["due_date"] = "2027-02-07T09:00:00"
    current["courses"][0]["grade_items"][0]["displayed_grade"] = "SECRET NEW GRADE"
    current["courses"][0]["announcements"].append(
        {"course_id": "1", "announcement_id": "2", "title": "Observed news", "body": "BODY"}
    )
    result = situation_json(current, previous=old, limit=10)
    change = result["comparison"]
    assert change["same_origin_verified"] is False
    assert change["event_count"] >= 3
    assert any("due_date" in event["fields"] for event in change["events"])
    assert any("displayed_grade" in event["fields"] for event in change["events"])
    assert any(event["status"] == "newly_observed" for event in change["events"])
    assert all(len(event["observation_id"]) == 64 for event in change["events"])
    assert [event["observation_id"] for event in change["events"]] == [
        event["observation_id"]
        for event in situation_json(current, previous=old, limit=10)["comparison"]["events"]
    ]
    assert "SECRET NEW GRADE" not in json.dumps(result)
    assert "BODY" not in json.dumps(result)


def test_ambiguous_identities_bounded_output_and_course_filter() -> None:
    first = course("1")
    first["assignments"][1]["id"] = "1"
    result = situation_json(snapshot(first, course("2")), course_ids=("1",), limit=1)
    selected = result["records"]["assignments"]
    assert selected["matching_count"] == 2
    assert selected["shown_count"] == 1
    assert selected["omitted_by_limit"] == 1
    assert selected["items"][0]["identity_ambiguous"] is True
    assert result["records"]["grades"]["items"][0]["identity_ambiguous"] is True
    assert result["snapshot"]["selected_course_count"] == 1


@pytest.mark.parametrize(
    "start,end", [("2027-02-30", None), ("2027-03-01", "2027-02-01"), ("20270201", None)]
)
def test_date_validation_is_strict(start: str, end: str | None) -> None:
    with pytest.raises(ReviewInputError, match="invalid_date_range"):
        situation_json(snapshot(course()), due_from=start, due_to=end)


def test_chronology_and_course_errors_are_fixed() -> None:
    old = snapshot(course())
    with pytest.raises(ReviewInputError, match="snapshots_not_chronological"):
        situation_json(old, previous=old)
    with pytest.raises(ReviewInputError, match="course_not_found"):
        situation_json(old, course_ids=("999",))


def test_previous_only_course_is_an_observation_not_a_deletion() -> None:
    old = snapshot(course("1"), stamp="2027-01-01T00:00:00+00:00")
    current = snapshot(stamp="2027-01-02T00:00:00+00:00")
    result = situation_json(current, previous=old)
    assert result["snapshot"]["selected_course_count"] == 0
    assert result["comparison"]["event_count"] == 1
    event = result["comparison"]["events"][0]
    assert event["status"] == "not_observed"
    assert event["presence"] == "only_in_older"


def test_source_status_change_is_explicit_without_treating_failure_as_empty() -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    current = copy.deepcopy(old)
    current["generated_at"] = "2027-01-02T00:00:00+00:00"
    current["partial"] = True
    current["courses"][0]["sources"]["assignments"] = state("failed")
    current["courses"][0]["assignments"] = []
    result = situation_json(current, previous=old)
    assert result["sources"][0]["sources"]["assignments"]["observed_count"] is None
    assert result["comparison"]["source_evidence_transitions"] == [
        {
            "course_id": "1",
            "source": "assignments",
            "previous_status": "success",
            "current_status": "failed",
            "previous_completeness": "unknown",
            "current_completeness": None,
            "comparison": "unknown_due_to_incomplete_source",
        }
    ]
    assert result["incomplete_evidence"] is True


def test_source_completeness_change_is_evidence_transition() -> None:
    old = snapshot(course(), stamp="2027-01-01T00:00:00+00:00")
    current = copy.deepcopy(old)
    current["generated_at"] = "2027-01-02T00:00:00+00:00"
    current["courses"][0]["sources"]["assignments"]["completeness"] = "below_page_size_boundary"
    result = situation_json(current, previous=old)
    transitions = result["comparison"]["source_evidence_transitions"]
    assert len(transitions) == 1
    assert transitions[0]["previous_status"] == transitions[0]["current_status"] == "success"
    assert transitions[0]["previous_completeness"] == "unknown"
    assert transitions[0]["current_completeness"] == "below_page_size_boundary"


def test_cli_is_offline_json_pure_and_export_exclusive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = write(tmp_path / "current.json", snapshot(course()))
    monkeypatch.setattr(cli, "_load_cli_config", lambda: pytest.fail("config read"))
    monkeypatch.setattr(cli, "_build_auth_service", lambda *_: pytest.fail("auth built"))
    monkeypatch.setattr(cli, "_build_course_service", lambda *_: pytest.fail("provider built"))
    result = runner.invoke(cli.app, ["student", "situation", str(doc), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["kind"] == "student_academic_situation"
    assert result.stderr == ""
    destination = tmp_path / "report.md"
    args = ["student", "situation", str(doc), "--format", "markdown", "--output", str(destination)]
    assert runner.invoke(cli.app, args).exit_code == 0
    assert destination.read_text(encoding="utf-8").startswith("# Offline academic situation")
    again = runner.invoke(cli.app, args)
    assert again.exit_code == 2
    assert destination.read_text(encoding="utf-8").startswith("# Offline academic situation")


def test_invalid_file_and_hostile_text_are_bounded(tmp_path: Path) -> None:
    bad = tmp_path / "private-name.json"
    bad.write_text("{bad", encoding="utf-8")
    result = runner.invoke(cli.app, ["student", "situation", str(bad), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "malformed_json" in result.stderr
    assert str(bad) not in result.stderr
    first = course()
    first["course"]["name"] = "<script>x</script> javascript:alert(1)"
    first["assignments"][0]["name"] = "\x1b[31m# hostile"
    rendered = render_situation(situation_json(snapshot(first)), markdown=True)
    assert "<script>" not in rendered
    assert "javascript:" not in rendered
    assert "\x1b" not in rendered
    assert "\\#" in rendered
