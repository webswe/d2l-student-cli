"""Measure bounded projected-evidence operations on fictional documents."""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from typing import Any

from d2l_cli.projected_evidence import MAX_INPUT_BYTES, load_evidence
from d2l_cli.projected_queries import compare, lookup, search, situation


def measured(fn: Callable[[], Any]) -> tuple[Any, float, int]:
    tracemalloc.start()
    start = time.perf_counter()
    result = fn()
    elapsed = (time.perf_counter() - start) * 1000
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, round(elapsed, 2), peak


def newer(doc: dict[str, Any]) -> dict[str, Any]:
    clone = copy.deepcopy(doc)
    clone["acquisition"]["started_at"] = "2027-01-02T09:00:00+00:00"
    clone["acquisition"]["completed_at"] = "2027-01-02T09:05:00+00:00"
    for entry in clone["courses"]:
        for state in entry["sources"].values():
            if state["observed_at"] is not None:
                state["observed_at"] = state["observed_at"].replace("2027-01-01", "2027-01-02")
    return clone


def expanded(template: dict[str, Any], count: int) -> dict[str, Any]:
    doc = copy.deepcopy(template)
    rows = doc["courses"][0]["assignments"]
    prototype = rows[0]
    rows[:] = []
    for index in range(count):
        row = copy.deepcopy(prototype)
        row["id"] = str(index + 100)
        rows.append(row)
    doc["courses"][0]["sources"]["assignments"]["observed_count"] = count
    return doc


def bench(doc: dict[str, Any], executable: Path, directory: Path) -> dict[str, Any]:
    path = directory / "current.json"
    raw = json.dumps(doc, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    path.write_bytes(raw)
    loaded, load_ms, load_peak = measured(lambda: load_evidence(path))
    summary, situation_ms, situation_peak = measured(lambda: situation(loaded))
    found, search_ms, search_peak = measured(lambda: search(loaded, query="task", limit=20))
    target_id = loaded["courses"][0]["assignments"][0]["id"]
    _, lookup_ms, lookup_peak = measured(
        lambda: lookup(loaded, course_id="1", assignment_id=target_id)
    )
    later = newer(loaded)
    compared, compare_ms, compare_peak = measured(lambda: compare(loaded, later))
    output, serialize_ms, serialize_peak = measured(lambda: json.dumps(summary, ensure_ascii=True))
    environment = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "TEMP", "TMP"}
    }
    environment["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    start = time.perf_counter()
    process = subprocess.run(  # noqa: S603 - explicit benchmark executable and fixed arguments
        [str(executable), "evidence", "situation", str(path), "--json"],
        cwd=directory,
        env=environment,
        capture_output=True,
        check=False,
        timeout=60,
    )
    subprocess_ms = round((time.perf_counter() - start) * 1000, 2)
    return {
        "input_bytes": len(raw),
        "assignment_count": len(doc["courses"][0]["assignments"]),
        "load_ms": load_ms,
        "load_peak_bytes": load_peak,
        "situation_ms": situation_ms,
        "situation_peak_bytes": situation_peak,
        "search_ms": search_ms,
        "search_peak_bytes": search_peak,
        "search_matches": found["matching_count"],
        "lookup_ms": lookup_ms,
        "lookup_peak_bytes": lookup_peak,
        "compare_ms": compare_ms,
        "compare_peak_bytes": compare_peak,
        "comparison_events": compared["event_count"],
        "serialization_ms": serialize_ms,
        "serialization_peak_bytes": serialize_peak,
        "output_bytes": len(output.encode("utf-8")),
        "subprocess_ms": subprocess_ms,
        "subprocess_exit": process.returncode,
        "subprocess_output_bytes": len(process.stdout),
        "subprocess_stderr_bytes": len(process.stderr),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--executable", type=Path, required=True)
    args = parser.parse_args()
    template = json.loads(args.fixture.read_text(encoding="utf-8"))
    executable = args.executable.resolve()
    with tempfile.TemporaryDirectory(prefix="d2l-evidence-bench-") as raw:
        directory = Path(raw)
        ordinary = bench(template, executable, directory)
        low, high = 1, 50_000
        best = 1
        while low <= high:
            mid = (low + high) // 2
            candidate = expanded(template, mid)
            size = len(json.dumps(candidate, separators=(",", ":")).encode("utf-8"))
            if size <= int(MAX_INPUT_BYTES * 0.95):
                best = mid
                low = mid + 1
            else:
                high = mid - 1
        near_limit = bench(expanded(template, best), executable, directory)
    print(json.dumps({"ordinary": ordinary, "near_limit": near_limit}, indent=2))
    return 0 if ordinary["subprocess_exit"] == near_limit["subprocess_exit"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
