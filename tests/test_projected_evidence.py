"""Fictional projected evidence contract and actual offline CLI regressions."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.projected_evidence import EvidenceError, load_evidence, validate_evidence
from d2l_cli.projected_queries import compare, lookup, search, situation
from d2l_cli.snapshot_compare import CompareInputError, load_snapshot_document

runner = CliRunner()


def field(value: str | None = None, state: str = "observed_value") -> dict[str, str | None]:
    return {"state": state, "value": value}


def sample() -> dict:
    """Fictional read with a displayed deadline but no submission state or score."""
    return {
        "kind": "projected_academic_evidence",
        "schema_version": 1,
        "evidence_profile": {"id": "fictional_projection", "version": 1},
        "acquisition": {
            "started_at": "2027-01-01T09:00:00+00:00",
            "completed_at": "2027-01-01T09:05:00+00:00",
            "requested_course_ids": ["1", "2"],
            "observed_course_ids": ["1", "2"],
            "requested_sources": ["assignments", "grades", "announcements"],
        },
        "courses": [
            {
                "course": {"id": "1", "code": field("BIO 101"), "name": field("Biology")},
                "sources": {
                    "assignments": {
                        "status": "success",
                        "observed_at": "2027-01-01T09:01:00+00:00",
                        "completeness": "potentially_truncated",
                        "observed_count": 3,
                    },
                    "grades": {
                        "status": "success",
                        "observed_at": "2027-01-01T09:02:00+00:00",
                        "completeness": "unknown",
                        "observed_count": 1,
                    },
                    "announcements": {
                        "status": "failed",
                        "observed_at": "2027-01-01T09:03:00+00:00",
                        "completeness": None,
                        "observed_count": None,
                    },
                },
                "assignments": [
                    {
                        "course_id": "1",
                        "id": "10",
                        "title": field("First task"),
                        "due_date": field("2027-02-02T23:59:00"),
                        "submission_status": field(None, "unavailable"),
                        "score": field(None, "unavailable"),
                    },
                    {
                        "course_id": "1",
                        "id": "11",
                        "title": field("Second task"),
                        "due_date": field(None, "observed_null"),
                        "submission_status": field(None, "unknown"),
                        "score": field(None, "unavailable"),
                    },
                    {
                        "course_id": "1",
                        "id": "12",
                        "title": field("Third task"),
                        "due_date": field(None, "unavailable"),
                        "submission_status": field(None, "unavailable"),
                        "score": field("90"),
                    },
                ],
                "grades": [
                    {
                        "course_id": "1",
                        "label": field("Exam"),
                        "displayed_grade": field("A"),
                        "displayed_points": field("90/100"),
                    }
                ],
                "announcements": [],
            },
            {
                "course": {"id": "2", "code": field("HIS 101"), "name": field("History")},
                "sources": {
                    "assignments": {
                        "status": "success",
                        "observed_at": "2027-01-01T09:04:00+00:00",
                        "completeness": "complete",
                        "observed_count": 0,
                    },
                    "grades": {
                        "status": "not_requested",
                        "observed_at": None,
                        "completeness": None,
                        "observed_count": None,
                    },
                    "announcements": {
                        "status": "success",
                        "observed_at": "2027-01-01T09:04:30+00:00",
                        "completeness": "complete",
                        "observed_count": 1,
                    },
                },
                "assignments": [],
                "grades": [],
                "announcements": [
                    {
                        "course_id": "2",
                        "id": "22",
                        "title": field("Welcome"),
                    }
                ],
            },
        ],
    }


def write(path: Path, value: dict) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_loader_and_legacy_separation(tmp_path: Path) -> None:
    path = write(tmp_path / "projected.json", sample())
    assert load_evidence(path)["kind"] == "projected_academic_evidence"
    with pytest.raises(CompareInputError) as caught:
        load_snapshot_document(path)
    assert caught.value.code == "invalid_structure"
    for command in (
        ["snapshot", "inspect"],
        ["student", "situation"],
        ["student", "search", "--query", "task"],
        ["student", "lookup", "--course", "1", "--assignment", "10"],
    ):
        result = runner.invoke(cli.app, [*command[:2], str(path), *command[2:], "--json"])
        assert result.exit_code == 1
        assert str(path) not in result.stderr


@pytest.mark.parametrize(
    "bad,code",
    [
        (
            lambda d: d["courses"][0]["assignments"][0]["score"].update(value="secret"),
            "invalid_structure",
        ),
        (lambda d: d["courses"][0]["assignments"][0].update(id="9" * 33), "invalid_structure"),
        (
            lambda d: d["courses"][0]["sources"]["assignments"].update(observed_count=True),
            "invalid_structure",
        ),
        (
            lambda d: d["acquisition"].update(completed_at="2027-01-01T08:00:00+00:00"),
            "invalid_chronology",
        ),
        (
            lambda d: d["courses"][0]["sources"]["grades"].update(
                observed_at="2027-01-01T10:00:00+00:00"
            ),
            "invalid_chronology",
        ),
        (lambda d: d["courses"][0]["grades"][0].update(course_id="2"), "invalid_structure"),
    ],
)
def test_rejects_contradictions(bad, code: str) -> None:
    doc = sample()
    bad(doc)
    with pytest.raises(EvidenceError) as caught:
        validate_evidence(doc)
    assert caught.value.code == code


def test_duplicate_keys_and_oversized_file(tmp_path: Path) -> None:
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text('{"kind":"projected_academic_evidence","kind":"x"}', encoding="utf-8")
    with pytest.raises(EvidenceError, match="malformed_json"):
        load_evidence(duplicate)
    huge = tmp_path / "huge.json"
    huge.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    with pytest.raises(EvidenceError, match="file_too_large"):
        load_evidence(huge)


def test_situation_search_lookup_and_privacy() -> None:
    doc = validate_evidence(sample())
    summary = situation(doc, due_from="2027-02-01", due_to="2027-02-03", limit=1)
    assignment = summary["records"]["assignments"]["items"][0]["record"]
    assert assignment["id"] == "10"
    assert assignment["displayed_calendar_date"] == "2027-02-02"
    assert assignment["submission_status"]["state"] == "unavailable"
    assert assignment["score"]["value"] is None
    assert summary["sources"][0]["sources"]["announcements"]["status"] == "failed"
    assert summary["sources"][1]["sources"]["assignments"]["observed_count"] == 0
    assert situation(doc)["due_date_counts"]["observed_null"] == 1
    assert situation(doc)["due_date_counts"]["unavailable"] == 1
    page = search(doc, query="task", kind="assignment", limit=1, offset=2)
    assert page["matching_count"] == 3
    assert page["items"][0]["assignment"]["id"] == "12"
    assert (page["omitted_before"], page["omitted_after"], page["end_of_results"]) == (2, 0, True)
    assert lookup(doc, course_id="1", assignment_id="10")["status"] == "unique_observed_match"
    assert lookup(doc, course_id="2", assignment_id="10")["status"] == "successfully_empty_source"
    assert lookup(doc, course_id="9", assignment_id="10")["status"] == "unknown_course"
    assert lookup(doc, course_id="1", assignment_id="12")["record"]["score"]["value"] is None
    assert (
        lookup(doc, course_id="1", assignment_id="12", show_grades=True)["record"]["score"]["value"]
        == "90"
    )
    assert (
        situation(doc)["records"]["grades"]["items"][0]["record"]["displayed_grade"]["value"]
        is None
    )


def test_comparison_availability_and_incompatibility() -> None:
    old = sample()
    new = copy.deepcopy(old)
    new["acquisition"]["started_at"] = "2027-01-02T09:00:00+00:00"
    new["acquisition"]["completed_at"] = "2027-01-02T09:05:00+00:00"
    for entry in new["courses"]:
        for state in entry["sources"].values():
            if state["observed_at"] is not None:
                state["observed_at"] = state["observed_at"].replace("2027-01-01", "2027-01-02")
    first = new["courses"][0]["assignments"][0]
    first["due_date"] = field("2027-02-03T23:59:00")
    first["submission_status"] = field(None, "observed_null")
    first["score"] = field(None, "unavailable")
    result = compare(validate_evidence(old), validate_evidence(new))
    statuses = {(e["assignment_id"], e["field"]): e["status"] for e in result["events"]}
    assert statuses[("10", "due_date")] == "observed_value_changed"
    assert statuses[("10", "submission_status")] == "field_became_available"
    assert ("10", "score") in statuses and statuses[("10", "score")] == "both_unavailable"
    assert not any(e["field"] == "score" and e["provider_value_change"] for e in result["events"])
    assert result["uncertainty_count"] == 4  # source outcomes and incomplete coverage
    new["evidence_profile"]["version"] = 2
    incompatible = compare(validate_evidence(old), validate_evidence(new))
    assert incompatible["status"] == "incompatible"
    assert "profile_mismatch" in incompatible["incompatibility_reasons"]


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (field(None, "observed_null"), field("2027-03-01T10:00:00"), "observed_null_became_value"),
        (field("2027-03-01T10:00:00"), field(None, "observed_null"), "observed_value_became_null"),
        (field("2027-03-01T10:00:00"), field(None, "unavailable"), "field_became_unavailable"),
        (field(None, "unknown"), field("2027-03-01T10:00:00"), "unknown_availability"),
    ],
)
def test_comparison_distinguishes_value_and_availability_transitions(
    before: dict[str, str | None], after: dict[str, str | None], expected: str
) -> None:
    old = sample()
    new = copy.deepcopy(old)
    old["courses"][0]["assignments"][0]["due_date"] = before
    new["courses"][0]["assignments"][0]["due_date"] = after
    new["acquisition"]["started_at"] = "2027-01-02T09:00:00+00:00"
    new["acquisition"]["completed_at"] = "2027-01-02T09:05:00+00:00"
    for entry in new["courses"]:
        for state in entry["sources"].values():
            if state["observed_at"] is not None:
                state["observed_at"] = state["observed_at"].replace("2027-01-01", "2027-01-02")
    events = compare(validate_evidence(old), validate_evidence(new))["events"]
    event = next(e for e in events if e["assignment_id"] == "10" and e["field"] == "due_date")
    assert event["status"] == expected
    assert event["provider_value_change"] == (
        expected in {"observed_null_became_value", "observed_value_became_null"}
    )
    assert "2027-03-01" not in json.dumps(events)


def test_lookup_source_outcomes_and_ambiguous_identity() -> None:
    doc = sample()
    doc["courses"][1]["sources"]["assignments"] = {
        "status": "failed",
        "observed_at": "2027-01-01T09:04:00+00:00",
        "completeness": None,
        "observed_count": None,
    }
    assert (
        lookup(validate_evidence(doc), course_id="2", assignment_id="10")["status"]
        == "failed_source"
    )
    doc["courses"][1]["sources"]["assignments"] = {
        "status": "not_requested",
        "observed_at": None,
        "completeness": None,
        "observed_count": None,
    }
    assert (
        lookup(validate_evidence(doc), course_id="2", assignment_id="10")["status"]
        == "unrequested_source"
    )
    doc["courses"][0]["assignments"].append(copy.deepcopy(doc["courses"][0]["assignments"][0]))
    doc["courses"][0]["sources"]["assignments"]["observed_count"] = 4
    assert (
        lookup(validate_evidence(doc), course_id="1", assignment_id="10")["status"]
        == "ambiguous_identity"
    )


def test_bool_versions_and_hostile_ids_are_rejected() -> None:
    doc = sample()
    doc["schema_version"] = True
    with pytest.raises(EvidenceError, match="unsupported_evidence_format"):
        validate_evidence(doc)
    doc = sample()
    doc["courses"][0]["assignments"][0]["id"] = "10\u202e"
    with pytest.raises(EvidenceError, match="invalid_structure"):
        validate_evidence(doc)


def test_actual_cli_never_loads_auth_or_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path / "fictional.json", sample())

    def poisoned() -> None:
        raise AssertionError("authentication boundary called")

    monkeypatch.setattr(cli, "_load_cli_config", poisoned)
    commands = [
        ["validate", str(path)],
        ["situation", str(path), "--due-from", "2027-02-01"],
        ["search", str(path), "--query", "task", "--limit", "1", "--offset", "2"],
        ["lookup", str(path), "--course", "1", "--assignment", "10"],
        ["compare", str(path), str(path)],
    ]
    for command in commands:
        result = runner.invoke(cli.app, ["evidence", *command, "--json"])
        assert result.exit_code == 0, (command[0], result.exception)
        assert json.loads(result.stdout)["schema_version"] == 1


def test_missing_requested_scope_and_searchable_availability(tmp_path: Path) -> None:
    doc = sample()
    doc["acquisition"]["requested_course_ids"] = ["1", "2", "3"]
    doc["acquisition"]["observed_course_ids"] = ["1"]
    doc["courses"] = doc["courses"][:1]
    entry = doc["courses"][0]
    for source in ("assignments", "grades", "announcements"):
        entry["sources"][source] = {
            "status": "success",
            "observed_at": "2027-01-01T09:01:00+00:00",
            "completeness": "complete",
            "observed_count": len(entry[source]),
        }
    entry["course"]["code"] = field(None, "unavailable")
    entry["course"]["name"] = field(None, "unknown")
    entry["assignments"][0]["title"] = field(None, "unavailable")
    path = write(tmp_path / "partial.json", doc)
    validated = validate_evidence(doc)
    scoped = situation(validated, course_ids=("1",))
    assert scoped["incomplete_evidence"] is False
    assert scoped["scope"]["acquisition_incomplete"] is True
    assert scoped["scope"]["missing_requested_course_ids"] == ["2", "3"]
    assert situation(validated)["incomplete_evidence"] is True
    assert situation(validated, course_ids=("2",))["scope"]["selected_missing_course_ids"] == ["2"]
    assert (
        lookup(validated, course_id="2", assignment_id="10")["status"]
        == "requested_course_not_observed"
    )
    course = search(validated, query="nothing", kind="course", course_id="1")
    assert course["unknown_evidence"] is True
    assert course["searchable_field_not_observed_counts"] == {"code": 1, "name": 1}
    assert course["searchable_field_availability_counts"] == {
        "code": {"unavailable": 1},
        "name": {"unknown": 1},
    }
    assert course["scope"]["query_source_incomplete"] is False
    assert (
        course["scope"]["acquisition_sources"][0]["sources"]["assignments"]["observed_count"] == 3
    )
    assignment = search(validated, query="nothing", kind="assignment", course_id="1")
    assert assignment["searchable_field_not_observed_counts"] == {"title": 1}
    assert assignment["searchable_field_availability_counts"]["title"] == {
        "observed_value": 2,
        "unavailable": 1,
    }
    assert search(validated, query="nothing", kind="course", course_id="2")["unknown_evidence"]
    for command in (
        ["situation", str(path), "--course", "1"],
        ["search", str(path), "--query", "nothing", "--kind", "course", "--course", "1"],
        ["lookup", str(path), "--course", "2", "--assignment", "10"],
    ):
        result = runner.invoke(cli.app, ["evidence", *command, "--json"])
        assert result.exit_code == 0
        assert json.loads(result.stdout)["scope"]["missing_requested_course_ids"] == ["2", "3"]
    empty = sample()
    empty["acquisition"]["requested_course_ids"] = []
    empty["acquisition"]["observed_course_ids"] = []
    empty["courses"] = []
    assert search(validate_evidence(empty), query="nothing")["unknown_evidence"]
    assert situation(validate_evidence(empty))["incomplete_evidence"]


def test_comparison_prioritizes_changes_and_exposes_coverage(tmp_path: Path) -> None:
    old = sample()
    old["acquisition"]["requested_course_ids"] = ["1", "2", "3"]
    old["acquisition"]["observed_course_ids"] = ["1"]
    old["courses"] = old["courses"][:1]
    entry = old["courses"][0]
    entry["assignments"] = [
        {
            "course_id": "1",
            "id": str(i),
            "title": field("Task"),
            "due_date": field("2027-02-01"),
            "submission_status": field(None, "unavailable"),
            "score": field(None, "unavailable"),
        }
        for i in range(100, 220)
    ]
    entry["sources"]["assignments"]["observed_count"] = 120
    new = copy.deepcopy(old)
    new["acquisition"].update(
        started_at="2027-01-02T09:00:00+00:00", completed_at="2027-01-02T09:05:00+00:00"
    )
    for source in new["courses"][0]["sources"].values():
        if source["observed_at"]:
            source["observed_at"] = source["observed_at"].replace("2027-01-01", "2027-01-02")
    new["courses"][0]["assignments"][-1]["due_date"] = field("2027-02-02")
    new["courses"][0]["assignments"][-2]["submission_status"] = field(None, "observed_null")
    result = compare(validate_evidence(old), validate_evidence(new))
    assert [(e["assignment_id"], e["status"]) for e in result["events"][:2]] == [
        ("219", "observed_value_changed"),
        ("218", "field_became_available"),
    ]
    assert result["event_category_counts"] == {
        "observed_changes": 1,
        "availability_transitions": 1,
        "continuing_uncertainty": 239,
    }
    assert result["event_category_omitted_by_limit"] == {
        "observed_changes": 0,
        "availability_transitions": 0,
        "continuing_uncertainty": 141,
    }
    assert any(e["reason"] == "requested_course_not_observed" for e in result["uncertainty"])
    source = next(
        e
        for e in result["source_evidence"]
        if e["course_id"] == "1" and e["source"] == "assignments"
    )
    assert source["previous"]["observed_count"] == 120
    assert source["previous"]["completeness"] == "potentially_truncated"
    assert source["field_comparable"] is True
    assert result["supported_field_comparison_sources"] == ["assignments"]
    assert result["deferred_field_comparison_sources"] == ["grades", "announcements"]
    assert "2027-02-02" not in json.dumps(result)
    tightly_bounded = compare(validate_evidence(old), validate_evidence(new), limit=1)
    assert tightly_bounded["event_category_omitted_by_limit"]["availability_transitions"] == 1
    assert tightly_bounded["event_category_omitted_by_limit"]["continuing_uncertainty"] == 239
    old_path = write(tmp_path / "old.json", old)
    new_path = write(tmp_path / "new.json", new)
    actual = runner.invoke(cli.app, ["evidence", "compare", str(old_path), str(new_path), "--json"])
    assert actual.exit_code == 0
    assert json.loads(actual.stdout)["event_category_counts"] == result["event_category_counts"]
