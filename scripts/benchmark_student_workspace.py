"""Synthetic, read-only performance probe for the offline student workspace."""

from __future__ import annotations

import copy
import json
import time
import tracemalloc
from pathlib import Path
from uuid import UUID

from d2l_cli.snapshot_compare import load_snapshot_document
from d2l_cli.student_workspace import plan_json, render_plan, render_workspace, workspace_json
from d2l_cli.study_board import create_board, load_board
from tests.test_student_review import course, snapshot, state


def measure(
    label: str, current: dict, board: dict | None = None, previous: dict | None = None
) -> None:
    root = Path(".benchmark-session-xxiii")
    root.mkdir(exist_ok=True)
    files = [("current", current)]
    if board is not None:
        files.append(("board", board))
    if previous is not None:
        files.append(("previous", previous))
    paths = {}
    for name, payload in files:
        path = root / f"{label}-{name}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        paths[name] = path
    tracemalloc.start()
    start = time.perf_counter()
    loaded = load_snapshot_document(paths["current"])
    prior = load_snapshot_document(paths["previous"]) if previous is not None else None
    saved_board = load_board(paths["board"])[0] if board is not None else None
    loading = time.perf_counter() - start
    start = time.perf_counter()
    workspace = workspace_json(loaded, board=saved_board, previous=prior)
    composing = time.perf_counter() - start
    start = time.perf_counter()
    plan = plan_json(saved_board) if saved_board is not None else None
    planning = time.perf_counter() - start
    start = time.perf_counter()
    rendered = render_workspace(workspace)
    if plan is not None:
        rendered += render_plan(plan)
    rendering = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(
        f"{label}: input={sum(p.stat().st_size for p in paths.values())} bytes "
        f"load={loading:.3f}s compose={composing:.3f}s plan={planning:.3f}s "
        f"render={rendering:.3f}s peak={peak / 1024 / 1024:.1f}MiB "
        f"output={len(rendered.encode())} bytes "
        f"courses_omitted={workspace['courses_omitted_by_limit']} "
        f"actions_omitted={workspace['board']['omitted_by_limit'] if workspace['board'] else 0}"
    )


def board_with_actions(n: int, *, notes: bool = False) -> dict:
    board = create_board(snapshot(course()))
    base = board["actions"][0]
    board["actions"] = []
    for i in range(n):
        action = copy.deepcopy(base)
        action["id"] = str(UUID(int=i + 1))
        action["note"] = "fictional note " + "x" * 480 if notes else None
        board["actions"].append(action)
    return board


def main() -> None:
    one = snapshot(course())
    for n in (1, 10, 20):
        measure(f"courses-{n}", snapshot(*(course(str(i + 1)) for i in range(n))))
    large = snapshot(course())
    template = large["courses"][0]["assignments"][0]
    large["courses"][0]["assignments"] = [{**template, "id": str(i + 1)} for i in range(20000)]
    measure("large-snapshot", large)
    for n in (1, 100, 1000):
        measure(f"board-{n}", one, board_with_actions(n))
    measure("large-notes", one, board_with_actions(1000, notes=True))
    prior = snapshot(course(), stamp="2026-12-31T00:00:00+00:00")
    measure("history-board", one, board_with_actions(1000), prior)
    partial = snapshot(course())
    partial["courses"][0]["sources"]["assignments"] = state("failed")
    partial["courses"][0]["assignments"] = []
    partial["partial"] = True
    measure("partial-read", partial, board_with_actions(100))
    duplicate = snapshot(course())
    duplicate["courses"][0]["assignments"][1]["id"] = "1"
    measure("duplicate-ids", duplicate, board_with_actions(100))
    hostile = snapshot(course())
    hostile["courses"][0]["course"]["name"] = "<script>x</script> " * 500
    measure("hostile-long", hostile, board_with_actions(100, notes=True))


if __name__ == "__main__":
    main()
