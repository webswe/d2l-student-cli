"""Synthetic offline workspace, planning and guide contracts."""

from __future__ import annotations

import copy
import json
import shlex
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.student_guide import guide_json, render_guide
from d2l_cli.student_review import ReviewInputError
from d2l_cli.student_workspace import plan_json, render_plan, render_workspace, workspace_json
from d2l_cli.study_board import BoardError, create_board, validate_board
from tests.test_student_review import course, snapshot, state, write

runner = CliRunner()


def _board() -> dict[str, object]:
    board = create_board(snapshot(course()))
    board["actions"][0]["note"] = "PRIVATE NOTE"
    board["actions"][0]["priority"] = "high"
    board["actions"][0]["state"] = "in_progress"
    board["actions"][0]["target_date"] = "2027-02-01"
    return validate_board(board)


def test_workspace_snapshot_only_and_board_composition() -> None:
    snap = snapshot(course())
    snap["courses"][0]["grade_items"][0]["displayed_grade"] = "PRIVATE GRADE"
    snap["courses"][0]["announcements"][0]["body"] = "PRIVATE BODY"
    plain = workspace_json(snap)
    assert plain["board"] is None
    assert plain["snapshot"]["saved_course_count"] == 1
    assert "PRIVATE GRADE" not in json.dumps(plain)
    assert "PRIVATE BODY" not in json.dumps(plain)
    assert "No board supplied" in render_workspace(plain)
    board = _board()
    result = workspace_json(snap, board=board, action_limit=1)
    assert result["board"]["counts"]["by_state"]["in_progress"] == 1
    assert result["board"]["same_origin_verified"] is False
    assert result["board"]["shown_actions"] == 1
    assert result["board"]["omitted_by_limit"] == len(board["actions"]) - 1
    assert "PRIVATE NOTE" not in json.dumps(result)
    assert "PRIVATE GRADE" in json.dumps(workspace_json(snap, show_grades=True))


def test_workspace_history_limits_and_source_distinctions() -> None:
    old = snapshot(course("2"), course("1"))
    new = copy.deepcopy(old)
    new["generated_at"] = "2027-01-02T00:00:00+00:00"
    new["courses"][0]["sources"]["grades"] = state("failed")
    new["courses"][0]["grade_items"] = []
    new["courses"][0]["sources"]["announcements"] = state("not_requested")
    new["courses"][0]["announcements"] = []
    new["courses"][1]["assignments"] = []
    result = workspace_json(new, previous=old, course_limit=1)
    assert result["courses_shown"] == 1
    assert result["courses_omitted_by_limit"] == 1
    assert result["totals"]["grades"]["failed"] == 1
    assert result["totals"]["announcements"]["not_requested"] == 1
    assert result["courses"][0]["sources"]["assignments"]["observed_count"] == 0
    assert result["comparison"]["same_origin_verified"] is False
    assert result["incomplete_evidence"] is True
    with pytest.raises(ReviewInputError, match="snapshots_not_chronological"):
        workspace_json(old, previous=new)


def test_plan_manual_sort_filters_and_note_privacy() -> None:
    board = _board()
    board["actions"][1]["state"] = "done"
    board["actions"][1]["priority"] = "low"
    board["actions"][1]["target_date"] = None
    board = validate_board(board)
    result = plan_json(board)
    assert result["actions"][0]["manual_state"] == "in_progress"
    assert result["actions"][0]["manual_priority"] == "high"
    assert result["counts"]["personal_planning_progress_percent"] == 50.0
    assert result["counts"]["with_target_date"] == 1
    assert "PRIVATE NOTE" not in json.dumps(result)
    assert "Personal planning progress" in render_plan(result)
    assert "PRIVATE NOTE" in json.dumps(plan_json(board, show_notes=True))
    assert plan_json(board, target_from="2027-02-01")["matching_actions"] == 1
    assert plan_json(board, state="done", priority="low")["matching_actions"] == 1
    assert plan_json(board, kind="personal")["matching_actions"] == 0
    assert plan_json(board, course_id="1")["matching_actions"] == 2
    with pytest.raises(BoardError, match="invalid_date_range"):
        plan_json(board, target_from="2027-03-01", target_to="2027-02-01")
    with pytest.raises(BoardError, match="invalid_target_date"):
        plan_json(board, target_from="2027-02-30")


def test_guide_is_inert_and_accurate() -> None:
    for topic in guide_json()["topics"]:
        result = guide_json(topic)
        assert result["offline"] is True
        assert all(line.startswith("d2l ") for line in result["command_templates"])
        assert "&&" not in render_guide(result)
    with pytest.raises(ValueError, match="unknown_guide_topic"):
        guide_json("private")


def test_every_guide_template_resolves_to_existing_command_and_flags() -> None:
    for topic in guide_json()["topics"]:
        for template in guide_json(topic)["command_templates"]:
            argv = shlex.split(template)
            assert argv.pop(0) == "d2l"
            # --help exits during parsing; no template is executed or file opened.
            result = runner.invoke(cli.app, [*argv, "--help"])
            assert result.exit_code == 0, (topic, template, result.output)


def test_saved_file_recovery_hints_keep_json_contract(tmp_path: Path) -> None:
    bad = tmp_path / "private-path.json"
    bad.write_text("{invalid", encoding="utf-8")
    args = ["student", "workspace", str(bad)]
    human = runner.invoke(cli.app, args)
    machine = runner.invoke(cli.app, [*args, "--json"])
    assert human.exit_code == machine.exit_code == 1
    assert human.stderr.startswith("error: cannot open workspace (malformed_json)\n")
    assert "hint:" in human.stderr
    assert "hint:" not in machine.stderr
    assert machine.stdout == ""
    assert str(bad) not in human.stderr + machine.stderr


def test_workspace_duplicate_identity_and_partial_association() -> None:
    snap = snapshot(course())
    snap["courses"][0]["assignments"][1]["id"] = snap["courses"][0]["assignments"][0]["id"]
    board = create_board(snap)
    result = workspace_json(snap, board=board)
    assert result["board"]["linked_observation_counts"]["identity_ambiguous"] == 2
    assert result["board"]["counts"]["assignment_linked"] == 2
    later = copy.deepcopy(snap)
    later["courses"][0]["sources"]["assignments"] = state("failed")
    later["courses"][0]["assignments"] = []
    result = workspace_json(later, board=board)
    assert result["board"]["linked_observation_counts"]["source_failed"] == 2
    assert result["totals"]["assignments"]["observed"] == 0


def test_hostile_saved_strings_are_inert_in_rendered_workspace() -> None:
    snap = snapshot(course())
    snap["courses"][0]["course"]["name"] = "<script>bad</script> javascript:alert(1)"
    snap["courses"][0]["course"]["code"] = "\x1b[31m# unsafe"
    report = render_workspace(workspace_json(snap), markdown=True)
    assert "<script>" not in report
    assert "javascript:" not in report
    assert "\x1b" not in report
    assert "\\#" in report


def test_cli_offline_json_exports_and_bad_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap_path = write(tmp_path / "current.json", snapshot(course()))
    board_path = write(tmp_path / "board.json", _board())

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("offline command reached live service")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    monkeypatch.setattr(cli, "_build_snapshot_service", forbidden)
    for args, kind in (
        (["student", "workspace", str(snap_path), "--board", str(board_path)], "student_workspace"),
        (["study", "plan", str(board_path)], "student_study_plan"),
        (["guide", "study-board"], "student_guided_workflow"),
    ):
        result = runner.invoke(cli.app, [*args, "--json"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["kind"] == kind
        assert result.stderr == ""
    result = runner.invoke(cli.app, ["student", "workspace", str(snap_path), "--json"])
    assert "8/10" not in result.stdout
    result = runner.invoke(
        cli.app, ["student", "workspace", str(snap_path), "--show-grades", "--json"]
    )
    assert result.exit_code == 0
    assert "8/10" in result.stdout
    result = runner.invoke(cli.app, ["study", "plan", str(board_path), "--show-notes", "--json"])
    assert result.exit_code == 0
    assert "PRIVATE NOTE" in result.stdout
    output = tmp_path / "workspace.md"
    args = ["student", "workspace", str(snap_path), "--format", "markdown", "--output", str(output)]
    assert runner.invoke(cli.app, args).exit_code == 0
    assert output.read_text(encoding="utf-8").startswith("# Offline student workspace")
    assert runner.invoke(cli.app, args).exit_code == 2
    bad = tmp_path / "private-path.json"
    bad.write_text("{oops", encoding="utf-8")
    result = runner.invoke(cli.app, ["student", "workspace", str(bad), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "private-path" not in result.stderr
    result = runner.invoke(cli.app, ["study", "plan", str(bad), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "private-path" not in result.stderr
    assert runner.invoke(cli.app, ["guide", "unknown-topic"]).exit_code == 2
    assert (
        runner.invoke(
            cli.app, ["study", "plan", str(board_path), "--output", str(output)]
        ).exit_code
        == 2
    )


def test_new_commands_reject_oversized_and_symlink_inputs(tmp_path: Path) -> None:
    oversized = tmp_path / "secret-snapshot.json"
    oversized.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    result = runner.invoke(cli.app, ["student", "workspace", str(oversized), "--json"])
    assert result.exit_code == 1
    assert "secret-snapshot" not in result.stderr
    board = write(tmp_path / "board.json", _board())
    link = tmp_path / "board-link.json"
    try:
        link.symlink_to(board)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    result = runner.invoke(cli.app, ["study", "plan", str(link), "--json"])
    assert result.exit_code == 1
    assert "not_a_regular_file" in result.stderr
