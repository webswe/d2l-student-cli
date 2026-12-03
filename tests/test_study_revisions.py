"""Synthetic, offline revision-management and recovery tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.study_board import (
    BoardError,
    add_action,
    create_board,
    encode_board,
    load_board,
    update_action,
)
from d2l_cli.study_revisions import (
    MAX_CHANGES_BYTES,
    MAX_HISTORY,
    batch,
    compare,
    find,
    history,
    load_changes,
    render,
    restore,
)
from tests.test_student_review import course, snapshot

runner = CliRunner()


def save(path: Path, board: dict) -> tuple[dict, str]:
    path.write_bytes(encode_board(board))
    return load_board(path)


def chain(tmp_path: Path) -> tuple[Path, Path, Path]:
    first = tmp_path / "v1.json"
    second = tmp_path / "v2.json"
    third = tmp_path / "v3.json"
    board, digest = save(first, create_board(snapshot(course())))
    revised, digest = save(second, add_action(board, digest, "Review notes", note="private-one"))
    save(
        third,
        update_action(
            revised, digest, revised["actions"][-1]["id"], state="done", note="private-two"
        ),
    )
    return first, second, third


def test_history_verified_missing_and_mismatch(tmp_path: Path) -> None:
    a, b, c = chain(tmp_path)
    single = history([a])
    assert single["status"] == "verified_supplied_chain"
    complete = history([c, a, b])
    assert complete["status"] == "verified_supplied_chain"
    assert [item["link"] for item in complete["entries"]] == [
        "root",
        "verified_adjacent",
        "verified_adjacent",
    ]
    incomplete = history([a, c])
    assert incomplete["status"] == "incomplete"
    assert incomplete["missing_links"] == [{"after_revision": 1, "before_revision": 3, "count": 1}]
    assert history([a, b, c], summary=True)["omitted_entries"] == 1
    changed = json.loads(c.read_text())
    changed["parent_sha256"] = "0" * 64
    c.write_text(json.dumps(changed))
    assert history([b, c])["status"] == "inconsistent"
    assert history([b, c])["entries"][-1]["link"] == "parent_hash_mismatch"


def test_history_rejects_conflicts_and_unsafe_inputs(tmp_path: Path) -> None:
    a, b, _ = chain(tmp_path)
    duplicate = tmp_path / "copy.json"
    duplicate.write_bytes(a.read_bytes())
    with pytest.raises(BoardError, match="duplicate_revision"):
        history([a, duplicate])
    with pytest.raises(BoardError, match="different_board"):
        other = tmp_path / "other.json"
        save(other, create_board(snapshot()))
        history([a, other])
    with pytest.raises(BoardError, match="invalid_history_count"):
        history([a] * (MAX_HISTORY + 1))
    malformed = tmp_path / "bad.json"
    malformed.write_text("{")
    with pytest.raises(BoardError, match="malformed_json"):
        history([malformed])
    symlink = tmp_path / "link.json"
    try:
        symlink.symlink_to(b)
    except (OSError, NotImplementedError):
        pass
    else:
        with pytest.raises(BoardError, match="not_a_regular_file"):
            history([symlink])
    altered = json.loads(b.read_text())
    altered["revised_at"] = "2000-01-01T00:00:00+00:00"
    b.write_text(json.dumps(altered))
    with pytest.raises(BoardError, match="inconsistent_chronology"):
        history([a, b])


def test_comparison_is_deterministic_and_hides_notes(tmp_path: Path) -> None:
    a, b, c = chain(tmp_path)
    first, first_hash = load_board(a)
    second, _ = load_board(b)
    third, _ = load_board(c)
    added = compare(first, first_hash, second)
    assert added["relationship"] == "verified_adjacent"
    assert added["changes"][0]["change"] == "added"
    assert "private-one" not in json.dumps(added)
    endpoint = compare(first, first_hash, third)
    assert endpoint["relationship"] == "nonadjacent_unverified"
    assert endpoint["endpoint_differences_only"] is True
    second_hash = load_board(b)[1]
    changed = compare(second, second_hash, third)
    assert changed["changes"][0]["fields"] == ["state"]
    assert changed["changes"][0]["values"]["state"] == {"old": "todo", "new": "done"}
    assert changed["changes"][0]["note_changed"] is True
    assert "private-one" not in json.dumps(changed)
    assert "private-two" not in render(changed, markdown=True)
    assert compare(second, second_hash, third) == changed
    with pytest.raises(BoardError, match="revision_order"):
        compare(third, load_board(c)[1], second)
    other = create_board(snapshot())
    with pytest.raises(BoardError, match="different_board"):
        compare(first, first_hash, other)


def test_comparison_fields_and_bounds(tmp_path: Path) -> None:
    a, b, _ = chain(tmp_path)
    old, digest = load_board(a)
    new, _ = load_board(b)
    old_action = old["actions"][0]
    new_action = new["actions"][0]
    new_action["priority"] = "high"
    new_action["target_date"] = "2027-03-01"
    new_action["title"] = "My title"
    new_action["assignment"]["title"] = "Observed renamed title"
    payload = compare(old, digest, new, limit=1)
    assert payload["observed_changes"] == 2
    assert payload["omitted_by_limit"] == 1
    fields = next(
        x["fields"]
        for x in compare(old, digest, new)["changes"]
        if x["action_id"] == old_action["id"]
    )
    assert fields == ["title", "priority", "target_date"]
    observed = next(
        x["observed_reference_fields"]
        for x in compare(old, digest, new)["changes"]
        if x["action_id"] == old_action["id"]
    )
    assert observed == ["title"]


def changes_file(path: Path, operations: list[dict]) -> Path:
    path.write_text(
        json.dumps(
            {"kind": "student_study_batch_changes", "schema_version": 1, "operations": operations}
        ),
        encoding="utf-8",
    )
    return path


def test_batch_order_one_revision_and_atomic_cli(tmp_path: Path) -> None:
    a, _, _ = chain(tmp_path)
    board, digest = load_board(a)
    task = board["actions"][0]["id"]
    changes = changes_file(
        tmp_path / "changes.json",
        [
            {"op_id": "p1", "op": "set", "task_id": task, "field": "priority", "value": "high"},
            {"op_id": "p2", "op": "set", "task_id": task, "field": "priority", "value": "low"},
            {
                "op_id": "n1",
                "op": "add",
                "title": "Practice topic",
                "priority": "normal",
                "note": "my note",
                "target_date": None,
            },
        ],
    )
    new, created = batch(board, digest, load_changes(changes))
    assert new["revision"] == 2 and new["parent_sha256"] == digest
    assert new["actions"][0]["priority"] == "low"
    assert len(created) == 1
    assert board["actions"][0]["priority"] == "normal"
    output = tmp_path / "batch.json"
    result = runner.invoke(
        cli.app, ["study", "batch", str(a), str(changes), "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    assert load_board(output)[0]["revision"] == 2
    assert a.read_bytes() == encode_board(board)
    failed = runner.invoke(
        cli.app, ["study", "batch", str(a), str(changes), "--output", str(output)]
    )
    assert failed.exit_code == 2
    assert output.exists()


@pytest.mark.parametrize(
    "bad,code",
    [
        (
            {"op_id": "x", "op": "set", "task_id": "not-an-id", "field": "state", "value": "done"},
            "invalid_task_id",
        ),
        (
            {
                "op_id": "x",
                "op": "set",
                "task_id": "00000000-0000-4000-8000-000000000001",
                "field": "state",
                "value": "submitted",
            },
            "invalid_state",
        ),
        (
            {
                "op_id": "x",
                "op": "add",
                "title": "x",
                "priority": "urgent",
                "note": None,
                "target_date": None,
            },
            "invalid_priority",
        ),
        (
            {
                "op_id": "x",
                "op": "add",
                "title": "x",
                "priority": "normal",
                "note": "x" * 501,
                "target_date": None,
            },
            "invalid_note",
        ),
        ({"op_id": "x", "op": "erase", "path": "anything"}, "unsupported_operation"),
    ],
)
def test_batch_bad_operations_leave_no_output(tmp_path: Path, bad: dict, code: str) -> None:
    a, _, _ = chain(tmp_path)
    before = a.read_bytes()
    path = changes_file(tmp_path / "bad-changes.json", [bad])
    output = tmp_path / "out.json"
    result = runner.invoke(cli.app, ["study", "batch", str(a), str(path), "--output", str(output)])
    assert result.exit_code == 1
    assert code in result.output
    assert not output.exists() and a.read_bytes() == before


def test_changes_strict_input(tmp_path: Path) -> None:
    path = tmp_path / "changes.json"
    path.write_text('{"kind":"student_study_batch_changes","kind":"student_study_batch_changes"}')
    with pytest.raises(BoardError, match="malformed_json"):
        load_changes(path)
    path.write_bytes(b"\xff")
    with pytest.raises(BoardError, match="malformed_json"):
        load_changes(path)
    path.write_bytes(b"x" * (MAX_CHANGES_BYTES + 1))
    with pytest.raises(BoardError, match="changes_too_large"):
        load_changes(path)
    changes_file(
        path,
        [
            {
                "op_id": "dup",
                "op": "add",
                "title": "a",
                "priority": "normal",
                "note": None,
                "target_date": None,
            }
        ]
        * 2,
    )
    with pytest.raises(BoardError, match="duplicate_operation"):
        load_changes(path)
    path.write_text(
        json.dumps({"kind": "student_study_batch_changes", "schema_version": 2, "operations": []})
    )
    with pytest.raises(BoardError, match="unsupported_schema"):
        load_changes(path)


def test_find_filters_unicode_and_no_notes(tmp_path: Path) -> None:
    a, b, _ = chain(tmp_path)
    board, _ = load_board(b)
    personal = board["actions"][-1]
    personal["title"] = "Café review"
    personal["note"] = "only-secret-note"
    result = find(board, "ＣＡＦÉ", kind="personal")
    assert result["matching_actions"] == 1
    assert result["actions"][0]["action_id"] == personal["id"]
    assert find(board, "only-secret-note")["actions"] == []
    assert find(board, "done", state="todo")["matching_actions"] == 0
    assert find(board, "normal", priority="high")["matching_actions"] == 0
    assert find(board, "1", course_id="1", kind="assignment")["matching_actions"] == 2
    assert find(board, "normal", limit=1)["omitted_by_limit"] == len(board["actions"]) - 1
    assert "only-secret-note" not in json.dumps(result)
    assert a.exists()


def test_restore_retains_later_actions_and_current_evidence(tmp_path: Path) -> None:
    a, b, c = chain(tmp_path)
    earlier, earlier_hash = load_board(b)
    current, current_hash = load_board(c)
    current["actions"][0]["assignment"]["title"] = "Current observed title"
    current, current_hash = save(c, current)
    restored, report = restore(current, current_hash, earlier, earlier_hash)
    assert restored["revision"] == current["revision"] + 1
    assert restored["parent_sha256"] == current_hash
    assert restored["actions"][-1]["state"] == "todo"
    assert restored["actions"][-1]["note"] == "private-one"
    assert restored["actions"][0]["assignment"]["title"] == "Current observed title"
    assert report["source_relationship"] == "verified_adjacent"
    assert c.read_bytes() == encode_board(current)
    # Nonadjacent restoration preserves actions created after the earlier revision.
    first, first_hash = load_board(a)
    nonadjacent, report = restore(current, current_hash, first, first_hash)
    assert report["source_relationship"] == "nonadjacent_unverified"
    assert len(nonadjacent["actions"]) == len(current["actions"])
    assert report["later_actions_retained"] == 1
    output = tmp_path / "restored.json"
    cli_result = runner.invoke(
        cli.app, ["study", "restore", str(c), str(b), "--output", str(output)]
    )
    assert cli_result.exit_code == 0, cli_result.output
    assert output.exists()
    assert (
        runner.invoke(
            cli.app, ["study", "restore", str(c), str(b), "--output", str(output)]
        ).exit_code
        == 2
    )


def test_cli_reports_json_purity_and_sanitization(tmp_path: Path) -> None:
    a, b, c = chain(tmp_path)
    board = json.loads(b.read_text())
    board["actions"][-1]["title"] = "<script> [bad](https://example.invalid)"
    b.write_text(json.dumps(board))
    cases = [
        ["history", str(a), str(b), "--json"],
        ["compare", str(a), str(b), "--json"],
        ["find", str(b), "--query", "script", "--json"],
    ]
    for args in cases:
        result = runner.invoke(cli.app, ["study", *args])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["schema_version"] == 1
        assert result.stdout.count("\n") == 1
        assert "private-one" not in result.stdout
    markdown = runner.invoke(
        cli.app, ["study", "find", str(b), "--query", "script", "--format", "markdown"]
    )
    assert markdown.exit_code == 0
    assert "https://example.invalid" not in markdown.stdout
    assert "<script>" not in markdown.stdout
    assert c.exists()


def test_restore_rejects_unrelated_and_mismatched_parent(tmp_path: Path) -> None:
    a, b, _ = chain(tmp_path)
    old, old_hash = load_board(a)
    current, current_hash = load_board(b)
    other = create_board(snapshot())
    with pytest.raises(BoardError, match="different_board"):
        restore(current, current_hash, other, old_hash)
    bad = copy.deepcopy(current)
    bad["parent_sha256"] = "0" * 64
    with pytest.raises(BoardError, match="parent_hash_mismatch"):
        restore(bad, current_hash, old, old_hash)


def test_restore_revives_missing_action_and_retains_later_one(tmp_path: Path) -> None:
    _, b, c = chain(tmp_path)
    earlier, earlier_hash = load_board(b)
    current, _ = load_board(c)
    revived_id = earlier["actions"][-1]["id"]
    current["actions"] = [x for x in current["actions"] if x["id"] != revived_id]
    current["actions"].append(
        {
            "id": "00000000-0000-4000-8000-000000000001",
            "title": "Later work",
            "state": "in_progress",
            "priority": "high",
            "note": "keep this",
            "target_date": None,
            "assignment": None,
        }
    )
    current, digest = save(c, current)
    result, report = restore(current, digest, earlier, earlier_hash)
    assert {a["id"] for a in result["actions"]} == {a["id"] for a in current["actions"]} | {
        revived_id
    }
    assert report["revived_actions"] == 1 and report["later_actions_retained"] == 1
    assert next(a for a in result["actions"] if a["title"] == "Later work")["note"] == "keep this"


def test_batch_rejects_unknown_task_after_valid_change(tmp_path: Path) -> None:
    a, _, _ = chain(tmp_path)
    board, digest = load_board(a)
    changes = changes_file(
        tmp_path / "changes.json",
        [
            {
                "op_id": "first",
                "op": "set",
                "task_id": board["actions"][0]["id"],
                "field": "state",
                "value": "done",
            },
            {
                "op_id": "second",
                "op": "set",
                "task_id": "00000000-0000-4000-8000-000000000001",
                "field": "state",
                "value": "done",
            },
        ],
    )
    with pytest.raises(BoardError, match="unknown_task"):
        batch(board, digest, load_changes(changes))
    output = tmp_path / "should-not-exist.json"
    result = runner.invoke(
        cli.app, ["study", "batch", str(a), str(changes), "--output", str(output)]
    )
    assert result.exit_code == 1 and not output.exists()
    assert load_board(a)[0]["actions"][0]["state"] == "todo"


def test_batch_symlink_input_and_output_refusal(tmp_path: Path) -> None:
    a, _, _ = chain(tmp_path)
    board, _ = load_board(a)
    changes = changes_file(
        tmp_path / "changes.json",
        [
            {
                "op_id": "x",
                "op": "set",
                "task_id": board["actions"][0]["id"],
                "field": "state",
                "value": "done",
            },
        ],
    )
    linked_input = tmp_path / "linked-changes.json"
    linked_output = tmp_path / "linked-output.json"
    try:
        linked_input.symlink_to(changes)
        linked_output.symlink_to(tmp_path / "missing.json")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    with pytest.raises(BoardError, match="not_a_regular_file"):
        load_changes(linked_input)
    result = runner.invoke(
        cli.app, ["study", "batch", str(a), str(changes), "--output", str(linked_output)]
    )
    assert result.exit_code == 2
    assert linked_output.is_symlink()


def test_batch_invalid_limits_and_title_renaming(tmp_path: Path) -> None:
    a, _, _ = chain(tmp_path)
    board, digest = load_board(a)
    changes = changes_file(
        tmp_path / "changes.json",
        [
            {
                "op_id": "rename",
                "op": "set",
                "task_id": board["actions"][0]["id"],
                "field": "title",
                "value": "New name",
            },
        ],
    )
    with pytest.raises(BoardError, match="cannot_rename_assignment"):
        batch(board, digest, load_changes(changes))
    too_many = [
        {
            "op_id": f"x{i}",
            "op": "add",
            "title": "x",
            "priority": "normal",
            "note": None,
            "target_date": None,
        }
        for i in range(101)
    ]
    changes_file(changes, too_many)
    with pytest.raises(BoardError, match="invalid_operation_count"):
        load_changes(changes)


def test_read_only_commands_do_not_write(tmp_path: Path) -> None:
    a, b, _ = chain(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert runner.invoke(cli.app, ["study", "compare", str(a), str(b), "--json"]).exit_code == 0
    assert (
        runner.invoke(cli.app, ["study", "find", str(b), "--query", "Review", "--json"]).exit_code
        == 0
    )
    assert runner.invoke(cli.app, ["study", "history", str(a), str(b), "--json"]).exit_code == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_new_study_commands_remain_offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("offline command reached live service")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    monkeypatch.setattr(cli, "_build_snapshot_service", forbidden)
    monkeypatch.setattr(cli, "_build_client", forbidden, raising=False)
    a, b, _ = chain(tmp_path)
    board, _ = load_board(b)
    changes = changes_file(
        tmp_path / "changes.json",
        [
            {
                "op_id": "s",
                "op": "set",
                "task_id": board["actions"][0]["id"],
                "field": "state",
                "value": "done",
            },
        ],
    )
    commands = [
        ["history", str(a), str(b), "--json"],
        ["compare", str(a), str(b), "--json"],
        ["find", str(b), "--query", "Review", "--json"],
        ["batch", str(b), str(changes), "--output", str(tmp_path / "v4.json")],
        ["restore", str(b), str(a), "--output", str(tmp_path / "v5.json")],
    ]
    for command in commands:
        result = runner.invoke(cli.app, ["study", *command])
        assert result.exit_code == 0, result.output
