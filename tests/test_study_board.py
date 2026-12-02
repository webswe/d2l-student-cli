"""Synthetic, offline personal study-board boundaries."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.study_board import (
    MAX_NOTE,
    MAX_TASKS,
    BoardError,
    add_action,
    board_report,
    create_board,
    encode_board,
    load_board,
    reconcile,
    render_report,
    update_action,
    validate_board,
)
from tests.test_student_review import course, snapshot, state, write

runner = CliRunner()


def test_empty_and_multicourse_creation_privacy() -> None:
    empty = create_board(snapshot())
    assert empty["actions"] == []
    first = course("1")
    second = course("2")
    first["sources"]["assignments"] = state("failed")
    first["assignments"] = []
    second["assignments"][0]["score"] = "SECRET SCORE"
    second["grade_items"][0]["displayed_grade"] = "SECRET GRADE"
    second["announcements"][0]["body"] = "SECRET BODY"
    board = create_board(snapshot(first, second))
    assert len(board["actions"]) == 2
    assert board["source"]["assignment_reads"][0]["status"] == "failed"
    assert all(a["state"] == "todo" and a["priority"] == "normal" for a in board["actions"])
    assert len({a["id"] for a in board["actions"]}) == 2
    assert "SECRET" not in json.dumps(board)
    assert board["source"]["same_origin_verified"] is False


def test_duplicate_ids_and_names_are_distinct_and_ambiguous() -> None:
    entry = course()
    entry["assignments"][1]["id"] = "1"
    board = create_board(snapshot(entry))
    assert len(board["actions"]) == 2
    assert all(a["assignment"]["identity_ambiguous"] for a in board["actions"])
    newer = snapshot(entry, stamp="2027-01-02T00:00:00+00:00")
    assert all(x["status"] == "identity_ambiguous" for x in reconcile(board, newer)["observations"])


def test_explicit_assignment_selection_uses_course_and_provider_id(tmp_path: Path) -> None:
    doc = snapshot(course("1"), course("2"))
    board = create_board(doc, selected_assignments=(("2", "1"),))
    assert len(board["actions"]) == 1
    assert board["actions"][0]["assignment"]["course_id"] == "2"
    assert board["actions"][0]["assignment"]["provider_id"] == "1"
    with pytest.raises(BoardError, match="unknown_assignment_selection"):
        create_board(doc, selected_assignments=(("2", "99"),))
    with pytest.raises(BoardError, match="duplicate_selection"):
        create_board(doc, selected_assignments=(("2", "1"), ("2", "1")))
    ambiguous = course("2")
    ambiguous["assignments"][1]["id"] = "1"
    with pytest.raises(BoardError, match="ambiguous_assignment_selection"):
        create_board(snapshot(ambiguous), selected_assignments=(("2", "1"),))
    snap = write(tmp_path / "snap.json", doc)
    output = tmp_path / "selected.json"
    result = runner.invoke(
        cli.app,
        ["study", "create", str(snap), "--assignment", "2:1", "--output", str(output)],
    )
    assert result.exit_code == 0, result.output
    assert len(load_board(output)[0]["actions"]) == 1
    invalid = runner.invoke(
        cli.app,
        ["study", "create", str(snap), "--assignment", "2", "--output", str(tmp_path / "bad.json")],
    )
    assert invalid.exit_code == 2


def test_manual_actions_revisions_and_strict_validation(tmp_path: Path) -> None:
    original = create_board(snapshot(course()))
    raw = encode_board(original)
    path = tmp_path / "board.json"
    path.write_bytes(raw)
    board, digest = load_board(path)
    revised = add_action(
        board, digest, "Review lecture notes", note="Chapter 1", target_date="2027-02-01"
    )
    task_id = revised["actions"][-1]["id"]
    assert revised["parent_sha256"] == digest
    assert revised["revision"] == 2
    assert path.read_bytes() == raw
    assert revised["actions"][-1]["assignment"] is None
    updated = update_action(
        revised, "a" * 64, task_id, state="done", priority="high", note="Chapter 2"
    )
    assert updated["actions"][-1]["state"] == "done"
    assert updated["actions"][-1]["priority"] == "high"
    assert updated["actions"][-1]["note"] == "Chapter 2"
    cleared = update_action(updated, "b" * 64, task_id, clear_note=True, clear_target_date=True)
    assert cleared["actions"][-1]["note"] is None
    assert cleared["actions"][-1]["target_date"] is None
    assert revised["actions"][-1]["note"] == "Chapter 1"
    with pytest.raises(BoardError, match="invalid_state"):
        update_action(revised, digest, task_id, state="submitted")
    with pytest.raises(BoardError, match="invalid_priority"):
        add_action(revised, digest, "Task", priority="urgent")
    with pytest.raises(BoardError, match="unknown_task"):
        update_action(revised, digest, "no such ID", state="done")
    with pytest.raises(BoardError, match="invalid_note"):
        add_action(revised, digest, "Task", note="x" * (MAX_NOTE + 1))
    duplicate = copy.deepcopy(revised)
    duplicate["actions"][-1]["id"] = duplicate["actions"][0]["id"]
    with pytest.raises(BoardError, match="invalid_board"):
        validate_board(duplicate)
    future = copy.deepcopy(revised)
    future["schema_version"] = 2
    with pytest.raises(BoardError, match="unsupported_schema"):
        validate_board(future)


def test_reconciliation_preserves_manual_state_and_evidence() -> None:
    entry = course()
    entry["sources"]["assignments"] = state("success", "below_page_size_boundary")
    board = create_board(snapshot(entry))
    board["actions"][0]["state"] = "done"
    board["actions"][0]["note"] = "My own note"
    newer_entry = copy.deepcopy(entry)
    newer_entry["assignments"][0]["name"] = "Changed title"
    newer_entry["assignments"][0]["due_date"] = "2027-02-10T09:00:00"
    newer_entry["assignments"][0]["submission_status"] = "Displayed: not submitted"
    newer_entry["assignments"].pop()
    newer = snapshot(newer_entry, stamp="2027-01-02T00:00:00+00:00")
    result = reconcile(board, newer)
    assert result["same_origin_verified"] is False
    assert result["planning_state_changed"] is False
    assert result["observations"][0]["manual_state"] == "done"
    assert {c["field"] for c in result["observations"][0]["changes"]} == {
        "title",
        "due_date",
        "submission_status",
    }
    assert result["observations"][1]["status"] == "not_observed"
    assert board["actions"][0]["assignment"]["title"] == "Same task"
    assert board["actions"][0]["note"] == "My own note"
    newer_entry["sources"]["assignments"] = state("failed")
    assert reconcile(board, newer)["observations"][0]["status"] == "source_failed"
    newer_entry["sources"]["assignments"] = state("not_requested")
    assert reconcile(board, newer)["observations"][0]["status"] == "source_not_requested"
    assert (
        reconcile(board, snapshot(stamp="2027-01-02T00:00:00+00:00"))["observations"][0]["status"]
        == "course_not_included"
    )
    with pytest.raises(BoardError, match="snapshots_not_chronological"):
        reconcile(board, snapshot(entry))


def test_reports_are_bounded_and_inert() -> None:
    entry = course()
    entry["assignments"][0]["name"] = "\x1b[31m<script>*unsafe*</script> https://example.invalid"
    board = create_board(snapshot(entry))
    board["actions"][0]["note"] = "<img src=x> *note* https://example.invalid"
    payload = board_report(board, limit=1, include_notes=False)
    assert payload["counts"]["observed_actions"] == 2
    assert payload["counts"]["shown_actions"] == 1
    assert payload["counts"]["omitted_by_limit"] == 1
    assert payload["actions"][0]["note"] is None
    markdown = render_report(board_report(board, limit=1), markdown=True)
    assert "https://example.invalid" not in markdown
    assert "<img" not in markdown
    assert "\x1b" not in markdown
    assert "\\*note\\*" in markdown


def test_limits() -> None:
    board = create_board(snapshot())
    sample = add_action(board, "a" * 64, "A")["actions"][0]
    board["actions"] = [copy.deepcopy(sample) for _ in range(MAX_TASKS)]
    for index, action in enumerate(board["actions"]):
        action["id"] = f"00000000-0000-4000-8000-{index:012x}"
    validate_board(board)
    with pytest.raises(BoardError, match="too_many_tasks"):
        add_action(board, "a" * 64, "Extra")


def test_cli_workflow_offline_exclusive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("offline study command reached live code")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    monkeypatch.setattr(cli, "_build_snapshot_service", forbidden)
    snap = write(tmp_path / "snap.json", snapshot(course()))
    original = snap.read_bytes()
    first = tmp_path / "board-1.json"
    result = runner.invoke(cli.app, ["study", "create", str(snap), "--output", str(first)])
    assert result.exit_code == 0, result.output
    assert snap.read_bytes() == original
    assert result.stdout == ""
    assert "SECRET" not in first.read_text(encoding="utf-8")
    duplicate = runner.invoke(cli.app, ["study", "create", str(snap), "--output", str(first)])
    assert duplicate.exit_code == 2
    second = tmp_path / "board-2.json"
    added = runner.invoke(
        cli.app,
        [
            "study",
            "add",
            str(first),
            "Practice algebra",
            "--note",
            "My note",
            "--output",
            str(second),
        ],
    )
    assert added.exit_code == 0, added.output
    task_id = load_board(second)[0]["actions"][-1]["id"]
    third = tmp_path / "board-3.json"
    updated = runner.invoke(
        cli.app,
        [
            "study",
            "update",
            str(second),
            "--task",
            task_id,
            "--state",
            "done",
            "--output",
            str(third),
        ],
    )
    assert updated.exit_code == 0, updated.output
    shown = runner.invoke(cli.app, ["study", "show", str(third), "--hide-notes", "--json"])
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.stdout)["kind"] == "student_study_board_report"
    assert "My note" not in shown.stdout
    newer = write(tmp_path / "newer.json", snapshot(course(), stamp="2027-01-02T00:00:00+00:00"))
    reviewed = runner.invoke(cli.app, ["study", "reconcile", str(third), str(newer), "--json"])
    assert reviewed.exit_code == 0, reviewed.output
    assert json.loads(reviewed.stdout)["kind"] == "student_study_reconciliation"
    assert load_board(third)[0]["actions"][-1]["state"] == "done"
    assert len(list(tmp_path.iterdir())) == 5


def test_cli_rejects_same_path_and_bad_input(tmp_path: Path) -> None:
    snap = write(tmp_path / "snap.json", snapshot())
    same = runner.invoke(cli.app, ["study", "create", str(snap), "--output", str(snap)])
    assert same.exit_code == 2
    bad = tmp_path / "private.json"
    bad.write_text("{bad", encoding="utf-8")
    result = runner.invoke(cli.app, ["study", "show", str(bad), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "private.json" not in result.stderr


def test_board_loader_rejects_duplicate_keys_and_links(tmp_path: Path) -> None:
    path = tmp_path / "board.json"
    path.write_text('{"kind":"a","kind":"b"}', encoding="utf-8")
    with pytest.raises(BoardError, match="malformed_json"):
        load_board(path)
    linked = tmp_path / "linked.json"
    try:
        linked.symlink_to(path)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    with pytest.raises(BoardError, match="not_a_regular_file"):
        load_board(linked)
    result = runner.invoke(cli.app, ["study", "show", str(linked), "--json"])
    assert result.exit_code == 1
    assert result.stdout == ""


def test_revision_export_rejects_link_destination(tmp_path: Path) -> None:
    snap = write(tmp_path / "snap.json", snapshot())
    target = tmp_path / "target.json"
    target.write_text("untouched", encoding="utf-8")
    linked = tmp_path / "new-board.json"
    try:
        linked.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    result = runner.invoke(cli.app, ["study", "create", str(snap), "--output", str(linked)])
    assert result.exit_code == 2
    assert target.read_text(encoding="utf-8") == "untouched"
