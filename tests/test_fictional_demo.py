"""Integrity and privacy boundaries of the checked-in fictional demonstration."""

from __future__ import annotations

import json
from pathlib import Path

from d2l_cli.snapshot_compare import compare_snapshots, load_snapshot_document
from d2l_cli.snapshot_inspect import inspect_json
from d2l_cli.student_workspace import plan_json, workspace_json
from d2l_cli.study_board import load_board
from d2l_cli.study_revisions import history

DEMO = Path(__file__).resolve().parents[1] / "examples" / "fictional"
BOARDS = [DEMO / f"board-v{number}.json" for number in range(1, 5)]


def test_demo_snapshots_preserve_realistic_source_distinctions() -> None:
    previous = load_snapshot_document(DEMO / "previous.json")
    current = load_snapshot_document(DEMO / "current.json")
    assert len(previous["courses"]) == len(current["courses"]) == 3
    assert previous["requested_sources"] == ["assignments", "grades"]
    assert current["requested_sources"] == ["assignments", "grades", "announcements"]
    assert current["partial"] is True
    for snapshot in (previous, current):
        for course in snapshot["courses"]:
            for source, records in (
                ("assignments", course["assignments"]),
                ("grades", course["grade_items"]),
                ("announcements", course["announcements"]),
            ):
                status = course["sources"][source]["status"]
                assert status != "not_requested" or source not in snapshot["requested_sources"]
                assert status == "success" or records == []
    assert current["courses"][1]["sources"]["assignments"]["status"] == "success"
    assert current["courses"][1]["assignments"] == []
    assert current["courses"][2]["sources"]["assignments"]["status"] == "failed"
    assert current["courses"][2]["assignments"] == []
    result = compare_snapshots(previous, current)
    assert result["summary"]["changed"] >= 2
    assert result["summary"]["unsupported"] >= 1


def test_demo_board_chain_and_report_privacy() -> None:
    current = load_snapshot_document(DEMO / "current.json")
    boards = [load_board(path)[0] for path in BOARDS]
    assert [board["revision"] for board in boards] == [1, 2, 3, 4]
    assert history(BOARDS)["status"] == "verified_supplied_chain"
    board = boards[-1]
    assert board["source"]["same_origin_verified"] is False
    assert board["actions"][-1]["note"].startswith("FICTIONAL PERSONAL NOTE")
    workspace = workspace_json(current, board=board)
    plan = plan_json(board)
    assert workspace["board"]["counts"]["personal_planning_progress_percent"] == 33.3
    assert plan["counts"]["personal_planning_progress_percent"] == 33.3
    for report in (workspace, plan):
        serialized = json.dumps(report)
        assert "FICTIONAL PERSONAL NOTE" not in serialized
        assert "FICTIONAL 8/10" not in serialized
        assert "FICTIONAL ANNOUNCEMENT BODY" not in serialized
    assert "FICTIONAL 8/10" in json.dumps(workspace_json(current, show_grades=True))
    assert "FICTIONAL PERSONAL NOTE" in json.dumps(plan_json(board, show_notes=True))
    # Inspection is a detailed academic view, so displayed values require private handling.
    assert "FICTIONAL 8/10" in json.dumps(inspect_json(current))
