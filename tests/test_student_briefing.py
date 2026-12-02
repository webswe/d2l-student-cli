"""Fictional records for the bounded student briefing."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

import d2l_cli.cli as cli
from d2l_cli.models.announcement import Announcement, AnnouncementCompleteness, AnnouncementListPage
from d2l_cli.models.assignment import Assignment
from d2l_cli.models.assignment_completeness import (
    AssignmentCompleteness,
    AssignmentCompletenessStatus,
    AssignmentListPage,
)
from d2l_cli.models.course import Course
from d2l_cli.models.grade import (
    FeedbackAvailability,
    GradeCompleteness,
    GradeItem,
    GradeListPage,
)
from d2l_cli.snapshot_service import Snapshot, SnapshotCourse, SnapshotService, SourceResult
from d2l_cli.student_briefing import briefing_json, render_briefing


def course(cid: str) -> Course:
    return Course(
        cid, f"BIO{cid}", f"Fictional {cid}", "Example term", True, True, False, None, None
    )


def entry(cid: str, *, failed: str | None = None) -> SnapshotCourse:
    assignments = (
        Assignment("1", cid, "Same task", "Submitted", None, datetime(2027, 2, 5, 9)),
        Assignment("2", cid, "Same task", None, None, datetime(2027, 2, 1, 12)),
        Assignment("3", cid, "Undated", None, None, None),
    )
    grades = tuple(
        GradeItem(cid, "Same label", "8/10", "B", None, FeedbackAvailability.NONE) for _ in range(2)
    )
    announcements = (
        Announcement(cid, "1", "Update <b>[x](javascript:1)</b> https://evil.test/a", None, "/x"),
        Announcement(cid, "2", "Another update", None, "/y"),
    )
    states = {
        "assignments": SourceResult("success", "below_page_size_boundary"),
        "grades": SourceResult("success", "unknown"),
        "announcements": SourceResult("success", "unknown"),
    }
    if failed:
        states[failed] = SourceResult("failed", error_code="NetworkUnavailableError")
    return SnapshotCourse(
        course(cid),
        states,
        () if failed == "assignments" else assignments,
        () if failed == "grades" else grades,
        () if failed == "announcements" else announcements,
    )


def snapshot(
    *entries: SnapshotCourse, sources: tuple[str, ...] = ("assignments", "grades", "announcements")
) -> Snapshot:
    selected = []
    for e in entries:
        states = {
            s: e.sources[s] if s in sources else SourceResult("not_requested")
            for s in ("assignments", "grades", "announcements")
        }
        selected.append(
            SnapshotCourse(
                e.course,
                states,
                e.assignments if "assignments" in sources else (),
                e.grade_items if "grades" in sources else (),
                e.announcements if "announcements" in sources else (),
            )
        )
    return Snapshot(
        "2026-12-01T00:00:00+00:00",
        sources,
        sources,
        tuple(selected),
        any(e.sources[s].status == "failed" for e in selected for s in sources),
        1 + len(selected) * len(sources),
    )


def test_records_dates_duplicates_and_limits() -> None:
    payload = briefing_json(snapshot(entry("1"), entry("2")), items_per_course=2)
    assert payload["kind"] == "student_briefing" and payload["schema_version"] == 1
    assert [c["course"]["id"] for c in payload["courses"]] == ["1", "2"]
    a = payload["courses"][0]["sources"]["assignments"]
    assert a["observed_count"] == 3 and a["returned_count"] == 2 and a["omitted_by_limit"] == 1
    assert a["recognized_due_date_count"] == 2 and a["unrecognized_due_date_count"] == 1
    assert [r["id"] for r in a["records"]] == ["2", "1"]
    assert [r["name"] for r in a["records"]] == ["Same task", "Same task"]
    assert len(payload["courses"][0]["sources"]["grades"]["records"]) == 2
    assert payload["courses"][0]["sources"]["grades"]["records"][0]["displayed_grade"] is None
    assert "body" not in payload["courses"][0]["sources"]["announcements"]["records"][0]
    assert (
        briefing_json(snapshot(entry("1")), items_per_course=4)["courses"][0]["sources"][
            "assignments"
        ]["records"][-1]["due_date"]
        is None
    )


def test_sources_failure_empty_and_grade_opt_in() -> None:
    payload = briefing_json(snapshot(entry("1", failed="grades"), entry("2")), show_grades=True)
    failed = payload["courses"][0]["sources"]["grades"]
    assert failed["status"] == "failed" and failed["observed_count"] is None
    assert payload["partial"] and payload["incomplete_evidence"]
    assert payload["courses"][1]["sources"]["grades"]["records"][0]["displayed_grade"] == "B"
    selected = briefing_json(snapshot(entry("1"), sources=("assignments",)))
    assert selected["courses"][0]["sources"]["grades"]["status"] == "not_requested"
    assert selected["courses"][0]["sources"]["grades"]["observed_count"] is None
    empty = briefing_json(
        snapshot(
            SnapshotCourse(
                course("1"),
                {
                    s: SourceResult("success", "unknown")
                    for s in ("assignments", "grades", "announcements")
                },
            )
        )
    )
    assert empty["courses"][0]["sources"]["assignments"]["observed_count"] == 0


def test_hostile_text_is_inert_and_json_is_bounded() -> None:
    hostile = entry("1")
    announcement = hostile.announcements[0]
    hostile = SnapshotCourse(
        hostile.course,
        hostile.sources,
        hostile.assignments,
        hostile.grade_items,
        (
            Announcement(
                "1",
                announcement.announcement_id,
                "\u202e" + announcement.title + "\x1b[31m",
                None,
                announcement.detail_reference,
            ),
            *hostile.announcements[1:],
        ),
    )
    payload = briefing_json(snapshot(hostile), items_per_course=1)
    output = render_briefing(payload, markdown=True)
    assert "https://evil.test" not in output and "<b>" not in output
    assert "](javascript:1)" not in output
    assert "\u202e" not in output and "\x1b" not in output
    assert "evil.test" not in json.dumps(payload)
    assert briefing_json(snapshot(hostile), items_per_course=1) == payload


def test_cli_validation_parity_exit_and_secure_export(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runner = CliRunner()
    calls: list[tuple[str, ...]] = []

    class Service:
        def get_snapshot(self, *, sources: tuple[str, ...], **_: object) -> Snapshot:
            calls.append(sources)
            return snapshot(entry("1"), sources=sources)

    class Auth:
        def header_provider(self) -> dict[str, str]:
            return {}

    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: Service())
    for args in (
        ("--items-per-course", "0"),
        ("--source", "calendar"),
        ("--format", "html"),
        ("--max-courses", "21"),
    ):
        assert runner.invoke(cli.app, ["student", "briefing", *args]).exit_code == 2
    assert not calls
    overview = runner.invoke(cli.app, ["student", "overview", "--source", "assignments"])
    brief = runner.invoke(cli.app, ["student", "briefing", "--source", "assignments", "--json"])
    assert overview.exit_code == brief.exit_code == 0
    assert calls == [("assignments",), ("assignments",)]
    assert json.loads(brief.stdout)["requested_sources"] == ["assignments"]
    path = tmp_path / "brief.md"
    args = ["student", "briefing", "--format", "markdown", "--output", str(path)]
    assert runner.invoke(cli.app, args).exit_code == 0 and path.exists()
    assert runner.invoke(cli.app, args).exit_code != 0


def test_all_failed_read_exits_one(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()

    class Service:
        def get_snapshot(self, **_: object) -> Snapshot:
            return snapshot(entry("1", failed="assignments"), sources=("assignments",))

    class Auth:
        def header_provider(self) -> dict[str, str]:
            return {}

    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: Service())
    result = runner.invoke(cli.app, ["student", "briefing", "--source", "assignments", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["courses"][0]["sources"]["assignments"]["status"] == "failed"


def test_provider_read_list_matches_student_overview(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Courses:
        def list_courses(self) -> list[Course]:
            calls.append("courses")
            return [course("1"), course("2")]

    class Assignments:
        def get_assignment_list(self, cid: str) -> AssignmentListPage:
            calls.append(f"assignments:{cid}")
            rows = entry(cid).assignments
            return AssignmentListPage(
                rows,
                AssignmentCompleteness(AssignmentCompletenessStatus.UNKNOWN, len(rows), None),
            )

    class Grades:
        def get_grade_list(self, cid: str) -> GradeListPage:
            calls.append(f"grades:{cid}")
            return GradeListPage(entry(cid).grade_items, 0, 4, False, GradeCompleteness.UNKNOWN)

    class Announcements:
        def get_announcement_list(self, cid: str) -> AnnouncementListPage:
            calls.append(f"announcements:{cid}")
            return AnnouncementListPage(entry(cid).announcements, AnnouncementCompleteness.UNKNOWN)

    class Auth:
        def header_provider(self) -> dict[str, str]:
            return {}

    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(
        cli,
        "_build_snapshot_service",
        lambda *_: SnapshotService(Courses(), Assignments(), Grades(), Announcements()),
    )
    runner = CliRunner()
    args = ["--source", "assignments", "--source", "announcements", "--max-courses", "2"]
    assert runner.invoke(cli.app, ["student", "overview", *args]).exit_code == 0
    overview_calls = calls[:]
    calls.clear()
    assert runner.invoke(cli.app, ["student", "briefing", *args]).exit_code == 0
    assert (
        calls
        == overview_calls
        == ["courses", "assignments:1", "announcements:1", "assignments:2", "announcements:2"]
    )
