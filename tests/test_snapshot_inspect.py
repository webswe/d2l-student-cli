"""`snapshot inspect`: offline exploration of one saved snapshot; fictional data only."""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.snapshot_compare import MAX_COURSES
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
BOUNDARY = "below_page_size_boundary"


def inspect(path: Path, *args: str) -> tuple[int, str, str]:
    result = runner.invoke(cli.app, ["snapshot", "inspect", str(path), *args])
    return result.exit_code, result.stdout, result.stderr


def jinspect(path: Path, *args: str) -> dict[str, Any]:
    code, out, err = inspect(path, "--json", *args)
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    doc = snapshot(
        course_entry(
            "1",
            assignments=[
                assignment("10", "Research outline", "2026-12-04T09:00:00"),
                assignment("11", "Lab report"),
            ],
            grades=[grade_row("Quiz 1", "8/10"), grade_row("Quiz 1", "9/10")],
            notices=[notice("7", "Seminar", "Bring your RESEARCH notebook to class")],
            states={"assignments": src(completeness=BOUNDARY)},
        ),
        course_entry(
            "2",
            assignments=[assignment("20", "Essay", cid="2")],
            states={"grades": src("failed"), "announcements": src("not_requested")},
        ),
    )
    return write(tmp_path / "snap.json", doc)


# ------------------------------------------------------------------ contents


def test_course_and_source_states_are_distinct(saved: Path) -> None:
    payload = jinspect(saved)
    assert payload["kind"] == "snapshot_inspection" and payload["schema_version"] == 1
    assert payload["offline"] is True and payload["current_state_verified"] is False
    states = {c["course"]["id"]: c["sources"] for c in payload["courses"]}
    assert states["1"]["assignments"] == {
        "status": "success",
        "completeness": BOUNDARY,
        "error_code": None,
        "record_count": 2,
        "matched_count": 2,
    }
    assert (
        states["2"]["grades"]["status"] == "failed"
        and states["2"]["grades"]["record_count"] is None
    )
    assert states["2"]["announcements"]["status"] == "not_requested"
    assert states["2"]["announcements"]["record_count"] is None
    assert states["1"]["announcements"]["completeness"] == "unknown"


def test_successful_empty_source_is_zero_not_missing(tmp_path: Path) -> None:
    path = write(tmp_path / "s.json", snapshot(course_entry("1")))
    payload = jinspect(path)
    assert payload["courses"][0]["sources"]["grades"]["record_count"] == 0
    _, out, _ = inspect(path)
    assert "grades: read ok, completeness unknown, 0 record(s)" in out


def test_text_output_labels_failed_unrequested_and_unknown(saved: Path) -> None:
    code, out, _ = inspect(saved)
    assert code == 0
    assert "This is a saved record, not Brightspace's current state." in out
    assert (
        "grades: read failed when saved (ProviderEndpointChangedError); not the same as empty"
        in out
    )
    assert "announcements: not requested when the snapshot was taken" in out
    assert "assignments: read ok, completeness unknown, 1 record(s)" in out


def test_records_from_failed_or_unrequested_sources_are_never_shown(tmp_path: Path) -> None:
    entry = course_entry(
        "1",
        grades=[grade_row("Ghost")],
        notices=[notice("1", "Ghost")],
        states={"grades": src("failed"), "announcements": src("not_requested")},
    )
    payload = jinspect(write(tmp_path / "s.json", snapshot(entry)))
    assert payload["records"] == []


def test_empty_snapshot_and_single_course(tmp_path: Path) -> None:
    empty = write(tmp_path / "e.json", snapshot())
    code, out, _ = inspect(empty)
    assert code == 0 and "The saved file contains no courses." in out
    assert jinspect(empty)["courses"] == []
    one = write(
        tmp_path / "o.json", snapshot(course_entry("1", assignments=[assignment("1", "A")]))
    )
    assert jinspect(one)["returned_record_count"] == 1


# ------------------------------------------------------------------ selection and search


def test_course_selection_by_id_code_or_name_is_exact_and_local(saved: Path) -> None:
    assert [c["course"]["id"] for c in jinspect(saved, "--course", "2")["courses"]] == ["2"]
    assert [c["course"]["id"] for c in jinspect(saved, "--course", "fic1")["courses"]] == ["1"]
    assert jinspect(saved, "--course", "FICTIONAL COURSE 2")["filters"]["courses_selected"] == 1
    both = jinspect(saved, "--course", "1", "--course", "2")
    assert both["filters"]["courses_selected"] == 2


@pytest.mark.parametrize("bad", ["3", "FIC", "Fictional"])  # no partial matching
def test_unknown_course_fails_closed_without_echo(saved: Path, bad: str) -> None:
    code, out, err = inspect(saved, "--course", bad)
    assert code == 1 and out == ""
    assert "matches a --course value" in err and bad not in err.replace("--course", "")


def test_source_selection(saved: Path) -> None:
    payload = jinspect(saved, "--source", "grades")
    assert payload["filters"]["sources"] == ["grades"]
    assert {r["source"] for r in payload["records"]} == {"grades"}
    assert set(payload["courses"][0]["sources"]) == {"grades"}


def test_search_matches_titles_and_announcement_bodies_without_printing_the_body(
    saved: Path,
) -> None:
    payload = jinspect(saved, "--search", "RESEARCH")
    titles = [(r["source"], r["title"]) for r in payload["records"]]
    assert titles == [("assignments", "Research outline"), ("announcements", "Seminar")]
    note = payload["records"][1]
    assert note["matched_in"] == ["body"] and note["body_present"] is True
    assert "body_preview" not in note and "notebook" not in json.dumps(payload)
    _, out, _ = inspect(saved, "--search", "research")
    assert "notebook" not in out and "matched in body" in out


def test_body_preview_is_opt_in_bounded_and_sanitized(tmp_path: Path) -> None:
    body = f"start{RLO}\x1b[31m https://evil.example/x " + "long " * 200
    path = write(tmp_path / "s.json", snapshot(course_entry("1", notices=[notice("1", "T", body)])))
    payload = jinspect(path, "--show-body-previews")
    preview = payload["records"][0]["body_preview"]
    assert len(preview) <= 300 and RLO not in preview and "\x1b" not in preview
    assert "evil.example" not in preview


def test_duplicate_grade_labels_are_kept_with_saved_positions_only(saved: Path) -> None:
    payload = jinspect(saved, "--source", "grades", "--course", "1")
    assert [(r["position"], r["displayed_grade"]) for r in payload["records"]] == [
        (0, "8/10"),
        (1, "9/10"),
    ]
    assert all("id" not in r for r in payload["records"])
    _, out, _ = inspect(saved, "--source", "grades")
    assert "saved position 1 (not an identity)" in out


def test_limit_bounds_records_and_reports_the_omission(saved: Path) -> None:
    payload = jinspect(saved, "--limit", "2")
    assert payload["returned_record_count"] == 2 and payload["matched_record_count"] == 6
    assert payload["omitted_by_limit"] == 4
    _, out, _ = inspect(saved, "--limit", "2")
    assert "4 more matching record(s) omitted by --limit." in out


def test_no_match_says_nothing_about_brightspace(saved: Path) -> None:
    code, out, _ = inspect(saved, "--search", "zzzz")
    assert code == 0 and "says nothing about Brightspace's current state" in out


def test_ordering_is_stable_across_runs(saved: Path) -> None:
    first, second = jinspect(saved), jinspect(saved)
    assert first == second


# ------------------------------------------------------------------ privacy and safety


def test_no_detail_reference_or_provider_url_ever_appears(saved: Path) -> None:
    for args in ([], ["--show-body-previews"], ["--format", "markdown"]):
        _, out, _ = inspect(saved, *args)
        assert "detail-ref" not in out and "/d2l/private" not in out
    assert "/d2l/private" not in json.dumps(jinspect(saved, "--show-body-previews"))


def test_hostile_saved_text_is_inert_in_every_format(tmp_path: Path) -> None:
    hostile = f"x{RLO}[evil](javascript:alert(1))\x1b[31m <script> https://evil.example/p"
    entry = course_entry(
        "1",
        assignments=[assignment("1", hostile)],
        grades=[grade_row(hostile, hostile)],
        notices=[notice("1", hostile, hostile)],
    )
    entry["course"]["code"] = hostile
    entry["course"]["name"] = hostile
    path = write(tmp_path / "s.json", snapshot(entry))
    for fmt in ("text", "markdown"):
        code, out, _ = inspect(path, "--format", fmt, "--show-body-previews")
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out
    payload = json.dumps(jinspect(path, "--show-body-previews"))
    assert RLO not in payload and "\\u001b" not in payload and "evil.example" not in payload


def test_json_stdout_is_pure(saved: Path) -> None:
    _, out, _ = inspect(saved, "--json")
    assert out.count("\n") == 1 and json.loads(out)["kind"] == "snapshot_inspection"


# ------------------------------------------------------------------ offline contract


def test_inspect_never_touches_network_credentials_config_or_services(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("network, credentials, config or provider services were touched")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    for name in (
        "_load_cli_config",
        "_build_auth_service",
        "_build_snapshot_service",
        "_build_content_service",
        "_build_assignment_overview_service",
        "_build_academic_overview_service",
    ):
        monkeypatch.setattr(cli, name, forbidden)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    for args in ([], ["--json"], ["--format", "markdown"], ["--search", "research"]):
        assert inspect(saved, *args)[0] == 0
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert before == after  # the saved file is untouched and nothing else was written


def test_nothing_is_written_unless_an_export_is_requested_and_it_matches_the_renderer(
    saved: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    _, shown, _ = inspect(saved, "--format", "markdown", "--search", "research")
    assert list(work.iterdir()) == []
    code, _, err = inspect(
        saved, "--format", "markdown", "--search", "research", "--output", "r.md"
    )
    assert code == 0 and "Wrote" in err
    assert (work / "r.md").read_text(encoding="utf-8") == shown
    assert inspect(saved, "--output", "r.md", "--format", "markdown")[0] != 0  # never overwrites
    assert inspect(saved, "--output", "r.exe")[0] == 2


# ------------------------------------------------------------------ file validation


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"not json", "malformed_json"),
        (b"[]", "invalid_structure"),
        (b"\xff\xfe{\x00", "unsupported_encoding_utf16"),
        (b"\xc3\x28", "invalid_encoding"),
        (b'{"schema_version": 2}', "unsupported_schema"),
        (b'{"schema_version": 1, "kind": "grades_overview"}', "invalid_structure"),
        (b'{"schema_version": 1, "courses": NaN}', "malformed_json"),
    ],
)
def test_invalid_files_fail_with_fixed_codes_and_no_content(
    tmp_path: Path, payload: bytes, code: str
) -> None:
    bad = tmp_path / "bad.json"
    bad.write_bytes(payload)
    exit_code, out, err = inspect(bad)
    assert exit_code == 1 and out == ""
    assert f"cannot inspect: {code}" in err
    assert str(tmp_path) not in err and "grades_overview" not in err


def test_invalid_file_json_failure_has_a_fixed_code(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{")
    code, out, err = inspect(bad, "--json")
    assert code == 1 and "cannot inspect: malformed_json" in out + err


def test_missing_oversized_symlink_and_directory_inputs_are_refused(tmp_path: Path) -> None:
    assert "file_unreadable" in inspect(tmp_path / "missing.json")[2]
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    assert "file_too_large" in inspect(big)[2]
    assert "not_a_regular_file" in inspect(tmp_path)[2]
    target = write(tmp_path / "t.json", snapshot())
    link = tmp_path / "link.json"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    assert "not_a_regular_file" in inspect(link)[2]


def test_too_many_courses_or_records_are_refused(tmp_path: Path) -> None:
    many = write(
        tmp_path / "m.json", snapshot(*[course_entry(str(n)) for n in range(1, MAX_COURSES + 2)])
    )
    assert "too_many_records" in inspect(many)[2]


def test_a_record_for_another_course_is_invalid(tmp_path: Path) -> None:
    bad = write(
        tmp_path / "b.json",
        snapshot(course_entry("1", assignments=[assignment("1", "A", cid="2")])),
    )
    assert "invalid_structure" in inspect(bad)[2]


def test_the_comparison_command_rules_are_unchanged(tmp_path: Path) -> None:
    good = write(tmp_path / "g.json", snapshot(course_entry("1")))
    result = runner.invoke(cli.app, ["snapshot", "compare", str(good), str(good)])
    assert result.exit_code == 0 and result.stdout.startswith("Snapshot comparison (offline")


# ------------------------------------------------------------------ option validation


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "quizzes"],
        ["--source", "grades", "--source", "grades"],
        ["--limit", "0"],
        ["--limit", "501"],
        ["--search", ""],
        ["--search", "x" * 101],
        ["--format", "html"],
        ["--json", "--format", "markdown"],
        ["--course", ""],
        ["--output", "r.exe"],
    ],
)
def test_invalid_options_exit_two_before_the_file_is_read(tmp_path: Path, args: list[str]) -> None:
    assert inspect(tmp_path / "does-not-exist.json", *args)[0] == 2


def test_large_bounded_snapshot_is_inspected_quickly(tmp_path: Path) -> None:
    entries = [
        course_entry(
            str(n),
            assignments=[assignment(str(k), f"Research task {k}", cid=str(n)) for k in range(200)],
            grades=[grade_row(f"Item {k}", cid=str(n)) for k in range(200)],
            notices=[notice(str(k), f"Note {k}", "research " * 20, cid=str(n)) for k in range(200)],
        )
        for n in range(1, 21)
    ]
    path = write(tmp_path / "large.json", snapshot(*entries))
    started = time.perf_counter()
    payload = jinspect(path, "--search", "research", "--limit", "500")
    assert payload["matched_record_count"] == 20 * 400 and payload["returned_record_count"] == 500
    assert time.perf_counter() - started < 10
