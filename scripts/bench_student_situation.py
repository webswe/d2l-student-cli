"""Deterministic fictional load, composition and serialization benchmark."""

from __future__ import annotations

import json
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

from d2l_cli.snapshot_compare import load_snapshot_document
from d2l_cli.student_situation import situation_json


def _source(status: str = "success") -> dict[str, Any]:
    return {
        "status": status,
        "completeness": "below_page_size_boundary" if status == "success" else None,
        "error_code": "FictionalReadFailure" if status == "failed" else None,
    }


def _document(
    courses: int,
    per_course: int,
    *,
    partial: bool = False,
    duplicate: bool = False,
    hostile: bool = False,
    newer: bool = False,
) -> dict[str, Any]:
    title = "Fictional assignment <script>x</script> " + ("X" * 1000 if hostile else "")
    entries = []
    for index in range(courses):
        cid = str(index + 1)
        failed = partial and index == courses - 1
        assignments = [
            {
                "id": "same" if duplicate and row < 2 else str(row),
                "course_id": cid,
                "name": title,
                "due_date": "2027-02-12T09:00:00" if newer and row == 0 else "2027-02-11T09:00:00",
                "submission_status": None,
                "score": None,
            }
            for row in range(per_course if not failed else 0)
        ]
        entries.append(
            {
                "course": {"id": cid, "code": f"FIC{cid}", "name": f"Fictional Course {cid}"},
                "sources": {
                    "assignments": _source("failed" if failed else "success"),
                    "grades": _source(),
                    "announcements": _source(),
                },
                "assignments": assignments,
                "grade_items": [
                    {
                        "course_id": cid,
                        "label": "Fictional quiz",
                        "displayed_grade": "8/10",
                        "displayed_points": None,
                        "displayed_weight": None,
                    }
                ],
                "announcements": [
                    {
                        "course_id": cid,
                        "announcement_id": "1",
                        "title": "Fictional notice",
                        "body": "Private fictional body",
                    }
                ],
            }
        )
    return {
        "schema_version": 1,
        "generated_at": "2027-01-02T00:00:00+00:00" if newer else "2027-01-01T00:00:00+00:00",
        "requested_sources": ["assignments", "grades", "announcements"],
        "partial": partial,
        "courses": entries,
    }


def main() -> None:
    cases = (
        ("one_course", 1, 2, False, False, False, False),
        ("ten_courses", 10, 100, False, False, False, False),
        ("twenty_courses", 20, 100, False, False, False, False),
        ("large_snapshot", 20, 1500, False, False, False, False),
        ("partial_reads", 20, 100, True, False, False, False),
        ("duplicate_ids", 10, 100, False, True, False, False),
        ("hostile_strings", 1, 250, False, False, True, False),
        ("historical_pair", 20, 100, False, False, False, True),
    )
    print("case,input_bytes,load_ms,compose_ms,serialize_ms,peak_mib,output_bytes,matching,omitted")
    with tempfile.TemporaryDirectory(prefix="d2l-situation-bench-") as raw:
        directory = Path(raw)
        for name, courses, per_course, partial, duplicate, hostile, history in cases:
            current_path = directory / "current.json"
            previous_path = directory / "previous.json"
            current_path.write_text(
                json.dumps(
                    _document(
                        courses,
                        per_course,
                        partial=partial,
                        duplicate=duplicate,
                        hostile=hostile,
                        newer=history,
                    )
                ),
                encoding="utf-8",
            )
            if history:
                previous_path.write_text(
                    json.dumps(_document(courses, per_course)), encoding="utf-8"
                )
            tracemalloc.start()
            started = time.perf_counter()
            current = load_snapshot_document(current_path)
            previous = load_snapshot_document(previous_path) if history else None
            loaded = time.perf_counter()
            payload = situation_json(current, previous=previous)
            composed = time.perf_counter()
            output = json.dumps(payload)
            serialized = time.perf_counter()
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            assignment = payload["records"]["assignments"]
            input_bytes = current_path.stat().st_size + (
                previous_path.stat().st_size if history else 0
            )
            print(
                f"{name},{input_bytes},{1000 * (loaded - started):.1f},"
                f"{1000 * (composed - loaded):.1f},{1000 * (serialized - composed):.1f},"
                f"{peak / 1048576:.1f},{len(output.encode('utf-8'))},"
                f"{assignment['matching_count']},{assignment['omitted_by_limit']}"
            )


if __name__ == "__main__":
    main()
