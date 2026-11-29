"""Offline performance regression guards (synthetic data; no provider, no network).

Wall-clock assertions are avoided in favour of invariants that do not depend on
the machine:

* the number of service calls never depends on how many records exist;
* work scales roughly linearly: an 8x larger input may not cost more than 40x
  (a quadratic regression would cost about 64x, and noise rarely exceeds 3x);
* peak memory for a maximum-size snapshot stays under a generous ceiling.

Ratios use the best of several runs to reject scheduler noise. Assumption: a
CPU with ordinary single-thread speed; nothing here asserts an absolute time
below several seconds.
"""

from __future__ import annotations

import json
import time
import tracemalloc
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from test_academic_views_cli import Reader, build, course, grade

from d2l_cli import cli
from d2l_cli.academic_views import (
    announcements_overview_json,
    assignments_dashboard_json,
    grades_overview_json,
    render_view_markdown,
    render_view_text,
    student_overview_json,
)
from d2l_cli.markdown_report import render_snapshot_markdown
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.providers.brightspace_content import parse_content_tree
from d2l_cli.snapshot_service import Snapshot, SnapshotService

COURSES = 10
SMALL, LARGE = 100, 800  # records per source per course (8x)
LINEAR_BUDGET_RATIO = 40.0


def loaded_service(per_source: int) -> tuple[SnapshotService, Reader]:
    ids = [str(100 + i) for i in range(COURSES)]
    service, _, reader = build([course(cid) for cid in ids])
    for cid in ids:
        reader.assignments[cid] = tuple(
            Assignment(
                str(10_000 + n),
                cid,
                f"Assignment {n}",
                "Submitted" if n % 3 else None,
                None,
                datetime(2026, 1 + n % 12, 1 + n % 27) if n % 4 else None,
            )
            for n in range(per_source)
        )
        reader.grades[cid] = tuple(
            grade(cid, f"Item {n % 40}", f"{n % 100}%", f"{n} / 100") for n in range(per_source)
        )
        reader.announcements[cid] = tuple(
            Announcement(cid, str(20_000 + n), f"Notice {n}", f"Body {n} " * 20, f"/d/{n}")
            for n in range(per_source)
        )
    return service, reader


def synthetic_snapshot(per_source: int) -> tuple[Snapshot, Reader]:
    service, reader = loaded_service(per_source)
    return service.get_snapshot(max_courses=COURSES, provider_order=True), reader


def best_of(runs: int, fn: Callable[[], object]) -> float:
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        fn()
        times.append(time.perf_counter() - started)
    return min(times)


def assert_linear(label: str, make: Callable[[int], Callable[[], object]]) -> None:
    small = best_of(5, make(SMALL))
    large = best_of(3, make(LARGE))
    # A floor keeps a sub-millisecond baseline from turning timer noise into a ratio.
    ratio = large / max(small, 0.002)
    assert ratio < LINEAR_BUDGET_RATIO, f"{label}: {ratio:.1f}x for 8x data (not near-linear)"


def test_service_call_count_is_independent_of_record_count() -> None:
    for per_source in (0, 5, 500):
        snapshot, reader = synthetic_snapshot(per_source)
        assert snapshot.service_calls == 1 + 3 * COURSES
        assert len(reader.calls) == 3 * COURSES  # exactly one read per course and source


def test_snapshot_normalization_is_near_linear() -> None:
    def make(n: int) -> Callable[[], object]:
        service, _ = loaded_service(n)
        return lambda: service.get_snapshot(max_courses=COURSES)

    assert_linear("snapshot normalization (sorted)", make)


@pytest.mark.parametrize(
    ("label", "build_view"),
    [
        ("grades overview", grades_overview_json),
        ("assignments dashboard (due sort)", lambda s: assignments_dashboard_json(s, sort="due")),
        ("announcements overview", lambda s: announcements_overview_json(s, items_per_course=100)),
        ("student overview", student_overview_json),
    ],
)
def test_cross_course_views_and_rendering_are_near_linear(
    label: str, build_view: Callable[[Snapshot], dict[str, Any]]
) -> None:
    def make(n: int) -> Callable[[], object]:
        snapshot, _ = synthetic_snapshot(n)

        def run() -> object:
            payload = build_view(snapshot)
            json.dumps(payload)
            render_view_text(payload)
            return render_view_markdown(payload)

        return run

    assert_linear(label, make)


def test_snapshot_serialization_and_markdown_are_near_linear() -> None:
    def make_json(n: int) -> Callable[[], object]:
        snapshot, _ = synthetic_snapshot(n)
        return lambda: json.dumps(cli._snapshot_to_json(snapshot))

    def make_markdown(n: int) -> Callable[[], object]:
        snapshot, _ = synthetic_snapshot(n)
        return lambda: render_snapshot_markdown(snapshot)

    assert_linear("snapshot json", make_json)
    assert_linear("snapshot markdown", make_markdown)


def test_content_tree_parsing_is_near_linear_for_wide_and_nested_trees() -> None:
    def wide(n: int) -> Callable[[], object]:
        topics = [
            {"TopicId": 1000 + i, "Title": f"T{i}", "TypeIdentifier": "File"} for i in range(n)
        ]
        payload = {"Modules": [{"ModuleId": 1, "Title": "M", "Topics": topics, "Modules": []}]}
        return lambda: parse_content_tree(payload, course_id="1")

    def many_modules(n: int) -> Callable[[], object]:
        modules = [
            {
                "ModuleId": i + 1,
                "Title": f"M{i}",
                "Topics": [{"TopicId": 100_000 + i, "Title": "t", "TypeIdentifier": "File"}],
                "Modules": [],
            }
            for i in range(n)
        ]
        return lambda: parse_content_tree({"Modules": modules}, course_id="1")

    assert_linear("content wide", wide)
    assert_linear("content many modules", many_modules)


def test_maximum_size_snapshot_stays_within_a_generous_memory_ceiling() -> None:
    tracemalloc.start()
    try:
        snapshot, _ = synthetic_snapshot(1_500)  # 10 courses x 3 sources x 1500 = 45 000 records
        text = json.dumps(cli._snapshot_to_json(snapshot))
        render_snapshot_markdown(snapshot)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(text) > 1_000_000  # the fixture really is large
    assert peak < 400 * 1024 * 1024  # 400 MiB: a structural regression, not a micro-optimisation


def test_filter_free_views_do_not_copy_the_snapshot_records() -> None:
    """The record tuples held by the snapshot are reused, not duplicated, by the views."""
    snapshot, _ = synthetic_snapshot(SMALL)
    before = [id(entry.assignments) for entry in snapshot.courses]
    assignments_dashboard_json(snapshot)
    grades_overview_json(snapshot)
    assert [id(entry.assignments) for entry in snapshot.courses] == before
