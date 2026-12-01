# ruff: noqa: E501  (expected report lines are asserted verbatim and are long by nature)
"""Session XIV: search grouping/title-only and the new `--summary` digests.

Every test protects a contract: defaults and JSON stay unchanged, options are validated before
credentials, no option adds a provider read, and incomplete evidence is never read as absence.
"""

from __future__ import annotations

import json
import socket
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.client.errors import ProviderEndpointChangedError
from d2l_cli.models.assignment import Assignment
from tests.test_academic_search import FakeContent, a, module, note, topic, tree_of
from tests.test_academic_views_cli import Auth, Reader, build, course, grade, run
from tests.test_snapshot_compare import (
    assignment,
    course_entry,
    grade_row,
    notice,
    snapshot,
    src,
    write,
)

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


# ================================================================== academic search


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> tuple[Reader, FakeContent]:
    service, _, reader = build([course("1", "ART100"), course("2", "BIO200")])
    content = FakeContent()
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.setattr(cli, "_build_content_service", lambda *_: content)
    reader.assignments["1"] = (a("10", "1", "Research outline", datetime(2026, 12, 4, 9)),)
    reader.assignments["2"] = (a("20", "2", "Research paper"),)
    reader.grades["1"] = (
        grade("1", "Research proposal", g="9/10"),
        grade("1", "Research proposal"),
    )
    reader.announcements["2"] = (
        note("7", "2", "Lab safety", "Bring a RESEARCH notebook"),
        note("8", "2", "Research seminar"),
    )
    content.trees["1"] = tree_of(
        "1", module("1", "Week 1", None, topic("10", "Research reading", "1"))
    )
    return reader, content


def search(*args: str) -> dict[str, Any]:
    code, out, err = run("academic", "search", "--json", "--query", "research", *args)
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


def test_default_search_json_is_exactly_the_original_shape(
    world: tuple[Reader, FakeContent],
) -> None:
    payload = search()
    assert not {"group_by", "groups", "title_only"} & set(payload)


def test_group_by_course_adds_counts_without_changing_results(
    world: tuple[Reader, FakeContent],
) -> None:
    base = search()
    grouped = search("--group-by", "course")
    assert grouped["results"] == base["results"]
    assert grouped["group_by"] == "course"
    assert [(g["course"]["id"], g["matched_count"]) for g in grouped["groups"]] == [
        ("1", 3),
        ("2", 3),
    ]


def test_group_by_source_reports_per_source_status_and_completeness(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, _ = world
    reader.assignments["2"] = BROKEN
    payload = search("--group-by", "source", "--source", "assignments", "--source", "content")
    groups = {g["source"]: g for g in payload["groups"]}
    assert (
        groups["assignments"]["courses_succeeded"] == 1
        and groups["assignments"]["courses_failed"] == 1
    )
    assert groups["assignments"]["completeness"] == ["unknown"]
    assert groups["content"]["matched_count"] == 1
    assert payload["results"] == search("--source", "assignments", "--source", "content")["results"]


def test_group_by_source_text_labels_sources_courses_and_failures(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, _ = world
    reader.assignments["2"] = BROKEN
    code, out, _ = run(
        "academic",
        "search",
        "--query",
        "research",
        "--group-by",
        "source",
        "--source",
        "assignments",
        "--source",
        "grades",
        "--source",
        "content",
    )
    assert code == 0
    assert "assignments (1 match(es))" in out and "grades (2 match(es))" in out
    assert "Read ok in 1 course(s), failed in 1; completeness: unknown." in out
    assert "- BIO200: read failed (ProviderEndpointChangedError); not the same as empty" in out
    assert "- [assignment] ART100 | Research outline" in out  # course code stays visible
    assert "position 0 (positional, not an identity)" in out and "position 1 (positional" in out
    assert "private.example" not in out


def test_title_only_excludes_body_matches_and_says_so(world: tuple[Reader, FakeContent]) -> None:
    both = search("--source", "announcements")
    titles = search("--source", "announcements", "--title-only")
    assert [r["title"] for r in both["results"]] == ["Lab safety", "Research seminar"]
    assert [r["title"] for r in titles["results"]] == ["Research seminar"]
    assert titles["title_only"] is True
    _, out, _ = run(
        "academic", "search", "--query", "research", "--source", "announcements", "--title-only"
    )
    assert "Announcement bodies were not searched (--title-only)." in out


@pytest.mark.parametrize(
    "extra", [["--group-by", "week"], ["--group-by", ""], ["--group-by", "Course"]]
)
def test_invalid_grouping_fails_before_config_or_credentials(
    monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("must not be reached")

    for name in ("_load_cli_config", "_build_auth_service", "_build_snapshot_service"):
        monkeypatch.setattr(cli, name, forbidden)
    assert run("academic", "search", "--query", "x", *extra)[0] == 2


def test_grouping_and_title_only_add_no_provider_reads(world: tuple[Reader, FakeContent]) -> None:
    reader, content = world
    run("academic", "search", "--query", "research", "--source", "content", "--source", "grades")
    baseline = (list(reader.calls), list(content.calls))
    for extra in (["--group-by", "source"], ["--group-by", "course"], ["--title-only"]):
        reader.calls.clear(), content.calls.clear()
        run(
            "academic",
            "search",
            "--query",
            "research",
            "--source",
            "content",
            "--source",
            "grades",
            *extra,
        )
        assert (reader.calls, content.calls) == baseline
    assert baseline == ([("grades", "1"), ("grades", "2")], ["1", "2"])


def test_zero_matches_grouped_by_source_is_not_absence(world: tuple[Reader, FakeContent]) -> None:
    code, out, _ = run("academic", "search", "--query", "zzzz", "--group-by", "source")
    assert code == 0 and "does not prove the item does not exist" in out
    assert "assignments (0 match(es))" in out


def test_hostile_text_is_inert_in_source_grouped_reports(world: tuple[Reader, FakeContent]) -> None:
    reader, _ = world
    reader.assignments["1"] = (
        a("10", "1", f"x{RLO}[e](javascript:1)\x1b[31m <script>research https://evil.example/"),
    )
    for fmt in ("text", "markdown"):
        code, out, _ = run(
            "academic", "search", "--query", "research", "--group-by", "source", "--format", fmt
        )
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out


# ================================================================== snapshot inspect --summary


def summary(path: Path, *args: str) -> tuple[int, str, str]:
    result = runner.invoke(cli.app, ["snapshot", "inspect", str(path), "--summary", *args])
    return result.exit_code, result.stdout, result.stderr


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    doc = snapshot(
        course_entry(
            "1",
            assignments=[assignment("1", "Research outline"), assignment("2", "Lab report")],
            grades=[grade_row("Quiz", "8/10")],
            notices=[notice("7", "Seminar", "research notebook")],
            states={"assignments": src(completeness="below_page_size_boundary")},
        ),
        course_entry(
            "2",
            assignments=[assignment("3", "Essay", cid="2")],
            states={"grades": src("failed"), "announcements": src("not_requested")},
        ),
    )
    return write(tmp_path / "snap.json", doc)


def test_summary_reports_courses_source_states_counts_and_unknown_completeness(saved: Path) -> None:
    code, out, _ = summary(saved)
    assert code == 0
    assert "Courses: 2 in the file, 2 selected." in out
    assert (
        "- assignments: read ok in 2 course(s), failed in 0, not requested in 0; completeness unknown in 1 of 2; 3 saved record(s)."
        in out
    )
    assert (
        "- grades: read ok in 1 course(s), failed in 1, not requested in 0; completeness unknown in 1 of 1; 1 saved record(s)."
        in out
    )
    assert "- announcements: read ok in 1 course(s), failed in 0, not requested in 1" in out
    assert "2 FIC2 grades: ProviderEndpointChangedError" in out
    assert "not Brightspace's current state" in out and "not an empty one" in out


def test_summary_counts_filtered_and_limited_records(saved: Path) -> None:
    _, out, _ = summary(saved, "--search", "research")
    assert "filtered out by --search" in out
    assert "5 saved in successfully read sources; 3 filtered out by --search; 0 more omitted" in out
    assert "2 would be shown" in out
    _, out, _ = summary(saved, "--limit", "2")
    assert "3 more omitted by --limit; 2 would be shown" in out


def test_summary_respects_course_and_source_selection(saved: Path) -> None:
    _, out, _ = summary(saved, "--course", "2", "--source", "grades")
    assert "Courses: 2 in the file, 1 selected." in out
    assert "- grades: read ok in 0 course(s), failed in 1" in out and "assignments:" not in out


def test_summary_of_an_empty_snapshot(tmp_path: Path) -> None:
    code, out, _ = summary(write(tmp_path / "e.json", snapshot()))
    assert code == 0 and "Courses: 0 in the file, 0 selected." in out


def test_summary_is_text_only_and_validated_before_the_file_is_read(tmp_path: Path) -> None:
    missing = tmp_path / "nope.json"
    assert summary(missing, "--json")[0] == 2
    assert summary(missing, "--limit", "0")[0] == 2


def test_summary_markdown_escapes_hostile_saved_text(tmp_path: Path) -> None:
    entry = course_entry("1", states={"grades": src("failed")})
    entry["course"]["code"] = f"X{RLO}[e](javascript:1)\x1b[31m <script>"
    path = write(tmp_path / "h.json", snapshot(entry))
    code, out, _ = summary(path, "--format", "markdown")
    assert code == 0 and out.startswith("# Snapshot inspection summary")
    assert (
        RLO not in out and "\x1b" not in out and "<script>" not in out and "](javascript" not in out
    )


def test_summary_stays_offline_and_never_modifies_or_adds_files(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("network, credentials, config or services were touched")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    for name in (
        "_load_cli_config",
        "_build_auth_service",
        "_build_snapshot_service",
        "_build_content_service",
    ):
        monkeypatch.setattr(cli, name, forbidden)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert summary(saved)[0] == 0 and summary(saved, "--format", "markdown")[0] == 0
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()} == before


def test_summary_export_matches_the_printed_digest_and_never_overwrites(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    _, shown, _ = summary(saved, "--format", "markdown")
    assert summary(saved, "--format", "markdown", "--output", "s.md")[0] == 0
    assert (work / "s.md").read_text(encoding="utf-8") == shown
    assert summary(saved, "--format", "markdown", "--output", "s.md")[0] != 0


def test_summary_invalid_file_uses_the_fixed_code_only(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"not json")
    code, out, err = summary(bad)
    assert code == 1 and out == "" and "cannot inspect: malformed_json" in err
    assert str(tmp_path) not in err


def test_default_inspection_output_is_unchanged_by_the_option(saved: Path) -> None:
    result = runner.invoke(cli.app, ["snapshot", "inspect", str(saved), "--json"])
    payload = json.loads(result.stdout)
    assert payload["kind"] == "snapshot_inspection" and "summary" not in payload
    assert "records" in payload


# ================================================================== assignments plan --summary


@pytest.fixture
def plan_world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Reader:
    service, _, rdr = build([course(str(n), f"C{n}") for n in range(1, 6)])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.chdir(tmp_path)
    rdr.assignments["1"] = (
        Assignment("1", "1", "A", None, None, datetime(2026, 12, 1, 8)),
        Assignment("2", "1", "B", None, None, datetime(2026, 12, 9, 8)),
        Assignment("3", "1", "C", None, None),
    )
    rdr.assignments["2"] = (Assignment("4", "2", "D", None, None, datetime(2026, 12, 3, 8)),)
    rdr.assignments["3"] = (Assignment("5", "3", "E", None, None),)  # unknown date only
    rdr.assignments["4"] = ()  # successful read, zero records
    rdr.assignments["5"] = BROKEN
    return rdr


def test_plan_summary_is_one_line_per_course_with_ranges_and_unknown_dates(
    plan_world: Reader,
) -> None:
    code, out, err = run("assignments", "plan", "--summary")
    assert code == 0 and "some course reads failed" in err
    assert (
        "- C1 — Fictional Course 1: 3 shown (2 dated on 2 date(s), 1 not recognized); displayed dates: 2026-12-01 to 2026-12-09; completeness unknown"
        in out
    )
    assert (
        "- C2 — Fictional Course 2: 1 shown (1 dated on 1 date(s), 0 not recognized); displayed dates: 2026-12-03;"
        in out
    )
    assert (
        "- C3 — Fictional Course 3: 1 shown (0 dated on 0 date(s), 1 not recognized); displayed dates: no recognized displayed date;"
        in out
    )
    assert "- C4 — Fictional Course 4: 0 shown (0 dated" in out  # successful zero, not a failure
    assert (
        "- C5 — Fictional Course 5: read failed (ProviderEndpointChangedError); not the same as empty"
        in out
    )
    assert out.count("\n- ") == 5 and "Result: partial - some reads failed" in out


def test_plan_summary_overrides_grouping_but_not_filters_or_limits(plan_world: Reader) -> None:
    _, out, _ = run("assignments", "plan", "--summary", "--group-by", "date", "--limit", "1")
    assert "Showing 1 of 5 observed assignment(s)" in out and "omitted by --limit" in out
    assert (
        "- C1 — Fictional Course 1: 1 shown" in out and "- C2 — Fictional Course 2: 0 shown" in out
    )
    _, out, _ = run("assignments", "plan", "--summary", "--search", "zzz")
    assert "0 shown" in out and "Showing 0 of 5" in out


def test_plan_summary_makes_no_deadline_claims(plan_world: Reader) -> None:
    for fmt in ("text", "markdown"):
        _, out, _ = run("assignments", "plan", "--summary", "--format", fmt)
        body = " ".join(
            x for x in out.lower().splitlines() if not x.startswith("dates are provider")
        )
        for forbidden in ("overdue", "due today", "due tomorrow", "late", "due soon"):
            assert forbidden not in body


def test_plan_summary_is_text_only_adds_no_reads_and_default_output_is_unchanged(
    plan_world: Reader,
) -> None:
    assert run("assignments", "plan", "--summary", "--json")[0] == 2
    run("assignments", "plan")
    baseline = list(plan_world.calls)
    plan_world.calls.clear()
    run("assignments", "plan", "--summary")
    assert plan_world.calls == baseline
    _, out, _ = run("assignments", "plan")
    assert (
        "Assignment plan (displayed due dates)" in out
        and "summary" not in out.lower().split("assignment plan")[0]
    )
    payload = json.loads(run("assignments", "plan", "--json")[1])
    assert "summary_only" not in payload


def test_plan_summary_export_matches_the_printed_digest(plan_world: Reader, tmp_path: Path) -> None:
    _, shown, _ = run("assignments", "plan", "--summary", "--format", "markdown")
    code, _, err = run(
        "assignments", "plan", "--summary", "--format", "markdown", "--output", "p.md"
    )
    assert code == 0 and "Wrote " in err
    strip = lambda t: "\n".join(x for x in t.splitlines() if not x.startswith("Generated:"))  # noqa: E731
    assert strip((tmp_path / "p.md").read_text(encoding="utf-8")) == strip(shown)


def test_plan_summary_with_every_read_failing_exits_one_and_writes_nothing(
    plan_world: Reader, tmp_path: Path
) -> None:
    for cid in "12345":
        plan_world.assignments[cid] = BROKEN
    code, _, err = run("assignments", "plan", "--summary", "--output", "p.txt")
    assert code == 1 and "no report written" in err and not (tmp_path / "p.txt").exists()
