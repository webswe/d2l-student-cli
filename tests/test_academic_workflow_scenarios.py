"""Student-workflow scenarios across the academic commands (fictional data, no provider).

Each test records the expected behaviour of one acceptance scenario so it stays true: partial and
unknown data stay visible, nothing is read beyond what the command already reads, and machine output
stays clean.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import (
    NotAuthenticatedError,
    ProviderEndpointChangedError,
    RequestBudgetExceededError,
)
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.snapshot_compare import compare_snapshots
from tests.test_academic_views_cli import Auth, Reader, build, course, grade, run

ESC = chr(27)
BEL = chr(7)
RLO = chr(0x202E)
CJK = chr(0x8BFE) + chr(0x7A0B)
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")
VIEWS = (
    ["grades", "overview"],
    ["assignments", "dashboard"],
    ["announcements", "overview"],
    ["student", "overview"],
)


def wire(monkeypatch: pytest.MonkeyPatch, *courses: object) -> Reader:
    service, _, reader = build(list(courses))  # type: ignore[arg-type]
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return reader


def ann(cid: str, aid: str, title: str, body: str | None = "text") -> Announcement:
    return Announcement(cid, aid, title, body, f"/d2l/lms/news/{aid}")


# 1 / 2: one course, twenty courses


def test_scenario_one_active_course(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = wire(monkeypatch, course("1", "ART100"))
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    code, out, err = run("grades", "overview")
    assert code == 0 and "ART100" in out and "Quiz" in out and err == ""


def test_scenario_twenty_courses_use_one_read_per_course_and_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, *(course(str(100 + i), f"C{i:02d}") for i in range(20)))
    code, out, _ = run("student", "overview", "--max-courses", "20", "--json")
    payload = json.loads(out)
    assert code == 0 and payload["course_count"] == 20
    assert len(reader.calls) == 60  # 20 courses x 3 sources, nothing more
    assert [c["course"]["id"] for c in payload["courses"]] == sorted(
        str(100 + i) for i in range(20)
    )


# 4: non-Latin course name


def test_scenario_non_latin_course_names_are_kept_in_json_and_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    named = course("1", "ART100")
    renamed = type(named)(
        named.id, named.code, CJK + " " + ESC + "[31mred", named.semester_name, True, True,
        False, None, None,
    )
    wire(monkeypatch, renamed)
    _, out, _ = run("grades", "overview", "--json")
    assert json.loads(out)["courses"][0]["course"]["name"].startswith(CJK)
    _, text, _ = run("grades", "overview")
    assert CJK in text and ESC not in text


# 5 / 8 / 9: no assignments, missing grades, mixed reads


def test_scenario_a_course_with_no_visible_assignments(monkeypatch: pytest.MonkeyPatch) -> None:
    wire(monkeypatch, course("1", "ART100"))
    code, out, _ = run("assignments", "dashboard")
    assert code == 0 and "No assignments to show." in out
    assert "Result: all requested reads returned" in out  # empty, not partial


def test_scenario_grade_items_without_a_displayed_grade(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = wire(monkeypatch, course("1", "ART100"))
    reader.grades["1"] = (grade("1", "Midterm"), grade("1", "Quiz", "A"))
    _, text, _ = run("grades", "overview")
    assert "Midterm" in text and "grade: unknown" in text
    _, out, _ = run("grades", "overview", "--json")
    items = json.loads(out)["courses"][0]["grade_items"]
    assert items[0]["displayed_grade"] is None and items[1]["displayed_grade"] == "A"
    assert "official final grade" in text and "calculated" in text


def test_scenario_mixed_grade_reads_exit_zero_and_all_failed_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    reader.grades["1"] = BROKEN
    reader.grades["2"] = (grade("2", "Quiz", "A"),)
    code, out, err = run("grades", "overview")
    assert code == 0 and "Quiz" in out and "not the same as empty" in out
    assert "secret" not in out + err and "private.example" not in out + err
    reader.grades["2"] = BROKEN
    code, _, _ = run("grades", "overview")
    assert code == 1


# 10 / 11 / 12: announcements without timestamps, empty filters, partial overview


def test_scenario_announcements_without_timestamps_make_no_recency_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("2", "BIO200"), course("1", "ART100"))
    reader.announcements["1"] = (ann("1", "11", "Welcome"), ann("1", "12", "Exam moved"))
    reader.announcements["2"] = (ann("2", "21", "Lab safety"),)
    _, text, _ = run("announcements", "overview")
    assert "not a newest-first feed" in text and "Timestamps are not available" in text
    assert text.index("Welcome") < text.index("Exam moved") < text.index("Lab safety")
    payload = json.loads(run("announcements", "overview", "--json")[1])
    assert payload["chronological_order_verified"] is False


def test_scenario_cross_course_filters_returning_nothing_are_not_empty_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"))
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    reader.announcements["1"] = (ann("1", "11", "Welcome"),)
    _, grades_text, _ = run("grades", "overview", "--search", "zzz")
    assert "0 of 1 observed grade item(s) match" in grades_text
    _, ann_text, _ = run("announcements", "overview", "--search", "zzz")
    assert "0 of 1 observed announcement(s) match" in ann_text
    payload = json.loads(run("grades", "overview", "--search", "zzz", "--json")[1])
    assert payload["courses"][0]["grade_item_count"] == 1  # observed count untouched by a filter


def test_scenario_partial_student_overview_keeps_successes_and_marks_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    reader.assignments["1"] = BROKEN
    reader.assignments["2"] = (Assignment("20", "2", "Lab", None, None, None),)
    code, out, err = run("student", "overview")
    assert code == 0 and "assignments: read failed" in out and "assignments: 1" in out
    assert "partial" in out.lower() and "warning" in err


# 14: snapshot comparison with a missing source


def test_scenario_snapshot_comparison_never_reads_a_failed_source_as_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def snapshot(fail: bool) -> dict[str, object]:
        service, _, reader = build([course("1", "ART100")])
        reader.grades["1"] = BROKEN if fail else (grade("1", "Quiz", "A"),)
        snap = service.get_snapshot(
            sources=("grades",), active_only=True, max_courses=5, provider_order=True
        )
        return json.loads(json.dumps(cli._snapshot_to_json(snap)))

    summary = compare_snapshots(snapshot(False), snapshot(True))["summary"]
    assert summary["unknown_due_to_incomplete_source"] == 1 and summary["not_observed"] == 0


# 15: Markdown containing hostile strings


def test_scenario_markdown_report_neutralizes_hostile_provider_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"))
    reader.assignments["1"] = (
        Assignment(
            "10",
            "1",
            "<script>alert(1)</script> [x](javascript:alert(2)) | `tick` " + RLO + "evil",
            None,
            None,
            None,
        ),
    )
    hostile = ann("1", "11", "# Heading <img src=x onerror=alert(3)>", "<b>x</b>")
    reader.announcements["1"] = (hostile,)
    for argv in (["assignments", "dashboard"], ["announcements", "overview"]):
        _, out, _ = run(*argv, "--format", "markdown")
        assert "<script" not in out and "<img" not in out and "<b>" not in out
        assert "](javascript:" not in out and RLO not in out and ESC not in out


# 16: invalid export destinations


@pytest.mark.parametrize("name", ["missing-dir/report.md", "CON.md", "report.exe", "report"])
def test_scenario_invalid_export_destinations_are_refused_before_any_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"))
    target = tmp_path / name
    code, out, err = run("grades", "overview", "--format", "markdown", "--output", str(target))
    assert code == 2 and out == "" and "--output rejected" in err
    assert reader.calls == [] and not target.exists()


def test_scenario_an_existing_export_is_never_overwritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    wire(monkeypatch, course("1", "ART100"))
    target = tmp_path / "report.md"
    target.write_text("mine", encoding="utf-8")
    code, _, err = run("grades", "overview", "--format", "markdown", "--output", str(target))
    assert code == 2 and "destination_exists" in err
    assert target.read_text(encoding="utf-8") == "mine"


# 17: console behaviour


def test_scenario_a_closed_pipe_ends_quietly_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Dead(io.StringIO):
        def write(self, text: str) -> int:
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self) -> None:
            raise BrokenPipeError(32, "Broken pipe")

    err = io.StringIO()
    monkeypatch.setattr(sys, "stdout", Dead())
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "argv", ["d2l", "diagnostics"])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code != 0 and "Traceback" not in err.getvalue()


# 18 / 19: expired session, request-budget exhaustion


@pytest.mark.parametrize("argv", [*VIEWS, ["courses", "list"]])
def test_scenario_an_expired_session_gives_a_login_hint_and_clean_stdout(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    class Expired:
        def header_provider(self) -> dict[str, str]:
            raise NotAuthenticatedError(
                "Brightspace session has expired or is no longer valid; "
                "run 'd2l auth login' to sign in again"
            )

    wire(monkeypatch, course("1", "ART100"))
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Expired())
    code, out, err = run(*argv, "--json")
    assert code == 1 and out == "" and "d2l auth login" in err
    assert "cookie" not in err.lower() and "token" not in err.lower()


def test_scenario_request_budget_exhaustion_is_a_failed_source_not_an_empty_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    reader.assignments["1"] = RequestBudgetExceededError("budget of 2 requests reached")
    reader.assignments["2"] = (Assignment("20", "2", "Lab", None, None, None),)
    code, out, _ = run("assignments", "dashboard", "--json")
    payload = json.loads(out)
    failed = payload["courses"][0]["source"]
    assert code == 0 and payload["partial"] is True
    assert failed["status"] == "failed" and failed["error_code"] == "RequestBudgetExceededError"
    assert payload["courses"][0]["assignment_count"] is None  # unknown, not zero
    assert [i["name"] for i in payload["items"]] == ["Lab"]


# 20: an external agent consuming JSON


@pytest.mark.parametrize("argv", VIEWS)
def test_scenario_agent_json_is_one_document_with_only_warnings_on_stderr(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    reader.grades["1"] = BROKEN
    reader.assignments["2"] = BROKEN
    code, out, err = run(*argv, "--json")
    assert code == 0
    document = json.loads(out)  # raises if stdout carried anything but one JSON document
    assert document["schema_version"] == 1 and out.endswith("\n") and out.count("\n") == 1
    assert all(line.startswith("warning:") for line in err.splitlines() if line.strip())
    assert out.isascii()


# request accounting: presentation options never add provider reads


@pytest.mark.parametrize(
    "extra",
    [
        [],
        ["--sort", "due"],
        ["--sort", "name"],
        ["--search", "task"],
        ["--limit", "1"],
        ["--due-date", "recognized"],
        ["--source-status", "success"],
        ["--format", "markdown"],
        ["--json"],
    ],
)
def test_presentation_options_do_not_change_the_provider_reads(
    monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    reader = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    reader.assignments["1"] = (Assignment("10", "1", "Task", None, None, None),)
    run("assignments", "dashboard")
    baseline = list(reader.calls)
    reader.calls.clear()
    code, _, _ = run("assignments", "dashboard", *extra)
    assert code == 0 and reader.calls == baseline == [("assignments", "1"), ("assignments", "2")]
