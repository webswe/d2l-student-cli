"""Offline synthetic study-board measurements; prints JSON, keeps no files."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

from d2l_cli.study_board import create_board, encode_board, load_board, revise
from d2l_cli.study_revisions import batch, compare, find, history, render, restore


def board_with_actions(count: int, note_size: int = 0, *, linked: bool = False) -> dict[str, Any]:
    board = create_board(
        {
            "generated_at": "2027-01-01T00:00:00+00:00",
            "partial": False,
            "requested_sources": [],
            "courses": [],
        }
    )
    if linked:
        board["source"]["requested_sources"] = ["assignments"]
        board["source"]["assignment_reads"] = [
            {"course_id": str(i), "status": "success", "completeness": None} for i in range(20)
        ]
    for index in range(count):
        course_id = str(index % 20)
        board["actions"].append(
            {
                "id": str(UUID(int=index + 1)),
                "title": "Fictional assignment" if linked else f"Fictional action {index:04d}",
                "state": "todo",
                "priority": "normal",
                "note": "n" * note_size if note_size else None,
                "target_date": None,
                "assignment": {
                    "course_id": course_id,
                    "course_code": f"COURSE-{course_id}",
                    "provider_id": str(index + 1),
                    "title": "Fictional assignment" * 10,
                    "due_date": "2027-02-01T09:00:00",
                    "submission_status": "Displayed as unknown",
                    "source_status": "success",
                    "source_completeness": None,
                    "identity_ambiguous": False,
                }
                if linked
                else None,
            }
        )
    return board


def measure(work: Callable[[], Any]) -> dict[str, float]:
    tracemalloc.start()
    start = time.perf_counter()
    work()
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"seconds": round(elapsed, 6), "peak_mib": round(peak / 1048576, 3)}


def main() -> None:
    rows = []
    with tempfile.TemporaryDirectory(prefix="study-benchmark-") as directory:
        root = Path(directory)
        for count, note_size, linked in (
            (10, 0, False),
            (100, 100, False),
            (1000, 500, False),
            (1000, 500, True),
        ):
            board = board_with_actions(count, note_size, linked=linked)
            raw = encode_board(board)
            digest = hashlib.sha256(raw).hexdigest()
            next_board = revise(board, digest)
            next_board["actions"][0]["state"] = "done"
            label = f"{count}-linked" if linked else str(count)
            board_path = root / f"board-{label}.json"
            next_path = root / f"next-{label}.json"
            board_path.write_bytes(raw)
            next_path.write_bytes(encode_board(next_board))
            changes = {
                "operations": [
                    {
                        "op_id": f"change-{i}",
                        "op": "set",
                        "task_id": board["actions"][i]["id"],
                        "field": "priority",
                        "value": "high",
                    }
                    for i in range(min(count, 100))
                ]
            }
            comparison = compare(board, digest, next_board)
            next_hash = hashlib.sha256(next_path.read_bytes()).hexdigest()
            rows.append(
                {
                    "actions": count,
                    "assignment_linked": linked,
                    "note_characters": note_size,
                    "input_bytes": len(raw),
                    "output_bytes": next_path.stat().st_size,
                    "rendered_bytes": len(render(comparison).encode("utf-8")),
                    "load": measure(partial(load_board, board_path)),
                    "compare": measure(partial(compare, board, digest, next_board)),
                    "batch": measure(partial(batch, board, digest, changes)),
                    "search": measure(partial(find, board, "fictional", limit=200)),
                    "restore": measure(partial(restore, next_board, next_hash, board, digest)),
                }
            )
        chain_rows = []
        for length in (2, 10, 20):
            board = board_with_actions(100, 100)
            paths = []
            for index in range(length):
                path = root / f"chain-{length}-{index}.json"
                data = encode_board(board)
                path.write_bytes(data)
                paths.append(path)
                if index < length - 1:
                    board = revise(board, hashlib.sha256(data).hexdigest())
            chain_rows.append(
                {
                    "revisions": length,
                    "total_bytes": sum(p.stat().st_size for p in paths),
                    "history": measure(partial(history, paths)),
                }
            )
    print(json.dumps({"synthetic": True, "boards": rows, "chains": chain_rows}, indent=2))


if __name__ == "__main__":
    main()
