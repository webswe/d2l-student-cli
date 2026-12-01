# ruff: noqa: E501  (fixtures and expected report lines are asserted verbatim)
"""`snapshot history-search`: identity, renames, evidence states, offline isolation, bounds."""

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
from d2l_cli import snapshot_history_search as hs
from tests.test_snapshot_compare import (
    BOUNDARY,
    course_entry,
    grade_row,
    notice,
    snapshot,
    src,
    write,
)
from tests.test_snapshot_timeline import asg

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
T1, T2, T3 = "2026-09-01T00:00:00+00:00", "2026-10-01T00:00:00+00:00", "2026-11-01T00:00:00+00:00"


def snap(stamp: str, *courses: dict[str, Any]) -> dict[str, Any]:
    return snapshot(*courses, stamp=stamp)


def files(tmp_path: Path, *docs: dict[str, Any]) -> list[str]:
    return [str(write(tmp_path / f"s{i}.json", d)) for i, d in enumerate(docs, start=1)]


def hsearch(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(cli.app, ["snapshot", "history-search", *args])
    return result.exit_code, result.stdout, result.stderr


def jsearch(paths: list[str], *extra: str, query: str = "research") -> dict[str, Any]:
    code, out, err = hsearch(*paths, "--query", query, "--json", *extra)
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


def labels(payload: dict[str, Any]) -> list[tuple[str, str]]:
    return [(r["source"], r["label"]) for r in payload["results"]]


# ------------------------------------------------------------------ identity and grouping


def test_assignment_matching_in_several_files_is_one_unique_record(tmp_path: Path) -> None:
    docs = [
        snap(T1, course_entry("1", assignments=[asg("55", "Research Paper")])),
        snap(
            T2, course_entry("1", assignments=[asg("55", "Research Paper", "2026-10-05T09:00:00")])
        ),
        snap(T3, course_entry("1", assignments=[asg("55", "Research Paper")])),
    ]
    payload = jsearch(files(tmp_path, *docs))
    (record,) = payload["results"]
    assert record["kind"] == "record" and record["record_id"] == "55"
    assert record["observed_in"] == [1, 2, 3] and record["matched_in"] == [1, 2, 3]
    assert (
        payload["summary"]["unique_records_matched"] == 1
        and payload["summary"]["matching_observations"] == 3
    )
    assert record["timeline"]["available"] is True
    assert (
        record["timeline"]["command"]
        == "d2l snapshot timeline <the same snapshot files> --course 1 --source assignments --id 55"
    )
    assert payload["kind"] == "snapshot_history_search" and payload["origin_verified"] is False


def test_a_renamed_assignment_keeps_its_provider_identity(tmp_path: Path) -> None:
    docs = [
        snap(T1, course_entry("1", assignments=[asg("55", "Research Paper")])),
        snap(T2, course_entry("1", assignments=[asg("55", "Final Essay")])),  # no longer matches
        snap(T3, course_entry("1", assignments=[asg("55", "Research Essay")])),
    ]
    paths = files(tmp_path, *docs)
    (record,) = jsearch(paths)["results"]
    assert record["observed_in"] == [1, 2, 3] and record["matched_in"] == [1, 3]
    assert record["renamed"] is True and record["names_seen"] == [
        "Research Paper",
        "Final Essay",
        "Research Essay",
    ]
    assert (
        record["unobserved_in"] == []
    )  # the title stopped matching; the record was still observed
    _, text, _ = hsearch(*paths, "--query", "research")
    assert "renamed between captures: Research Paper -> Final Essay -> Research Essay" in text


def test_records_sharing_a_title_but_not_an_id_are_never_merged(tmp_path: Path) -> None:
    entry = course_entry("1", assignments=[asg("55", "Research"), asg("56", "Research")])
    payload = jsearch(files(tmp_path, snap(T1, entry), snap(T2, entry)))
    assert [r["record_id"] for r in payload["results"]] == ["55", "56"]
    assert payload["summary"]["unique_records_matched"] == 2


def test_announcements_with_repeated_titles_but_different_ids_and_body_only_matches(
    tmp_path: Path,
) -> None:
    a = course_entry(
        "1", notices=[notice("5", "Notice", "see research plan"), notice("6", "Notice", "other")]
    )
    b = course_entry(
        "1",
        notices=[
            notice("5", "Notice", "see research plan"),
            notice("6", "Notice", "other"),
            notice("7", "Research seminar"),
        ],
    )
    paths = files(tmp_path, snap(T1, a), snap(T2, b))
    payload = jsearch(paths)
    assert [(r["record_id"], r["matched_fields"]) for r in payload["results"]] == [
        ("5", ["body"]),
        ("7", ["title"]),
    ]
    five = payload["results"][0]
    assert five["observed_in"] == [1, 2] and payload["results"][1]["observed_in"] == [2]
    assert payload["results"][1]["unobserved_in"] == [
        {"order": 1, "state": "not_found_insufficient_evidence"}
    ]
    for blob in (json.dumps(payload), hsearch(*paths, "--query", "research")[1]):
        assert "see research plan" not in blob and "detail" not in blob.lower().replace(
            "detail references", ""
        )


def test_duplicate_grade_labels_are_individual_observations_without_identity(
    tmp_path: Path,
) -> None:
    a = course_entry(
        "1", grades=[grade_row("Research quiz", "7/10"), grade_row("Research quiz", "8/10")]
    )
    b = course_entry("1", grades=[grade_row("Research quiz", "9/10")])
    paths = files(tmp_path, snap(T1, a), snap(T2, b))
    payload = jsearch(paths)
    obs = payload["results"]
    assert [(r["kind"], r["observed_in"], r["position"], r["record_id"]) for r in obs] == [
        ("observation", [1], 0, None),
        ("observation", [1], 1, None),
        ("observation", [2], 0, None),
    ]
    assert all(
        r["timeline"]["available"] is False and "no provider identity" in r["timeline"]["reason"]
        for r in obs
    )
    assert (
        payload["summary"]["grade_observations_matched"] == 3
        and payload["summary"]["unique_records_matched"] == 0
    )
    text = hsearch(*paths, "--query", "research")[1]
    assert "not an identity; not followed across snapshots" in text
    for blob in (text, json.dumps(payload)):
        assert "7/10" not in blob and "9/10" not in blob  # no grade values


def test_different_provider_ids_with_the_same_label_in_two_courses_stay_separate(
    tmp_path: Path,
) -> None:
    entries = [
        course_entry("1", assignments=[asg("55", "Research")]),
        course_entry("2", assignments=[asg("55", "Research", cid="2")]),
    ]
    payload = jsearch(files(tmp_path, snap(T1, *entries), snap(T2, *entries)))
    assert [(r["course"]["id"], r["record_id"]) for r in payload["results"]] == [
        ("1", "55"),
        ("2", "55"),
    ]


def test_duplicate_provider_id_within_one_snapshot_is_flagged_ambiguous(tmp_path: Path) -> None:
    a = course_entry("1", assignments=[asg("55", "Research A"), asg("55", "Research B")])
    b = course_entry("1", assignments=[asg("55", "Research A")])
    (record,) = jsearch(files(tmp_path, snap(T1, a), snap(T2, b)))["results"]
    assert record["ambiguous_in"] == [1]


# ------------------------------------------------------------------ evidence states


def test_unobserved_snapshots_carry_distinct_reasons_never_a_single_missing_state(
    tmp_path: Path,
) -> None:
    proven = {"assignments": src(completeness=BOUNDARY)}
    docs = [
        snap(T1, course_entry("1", assignments=[asg("55", "Research")], states=proven)),
        snap("2026-09-10T00:00:00+00:00", course_entry("1", states=proven)),
        snap("2026-09-20T00:00:00+00:00", course_entry("1")),
        snap("2026-10-01T00:00:00+00:00", course_entry("1", states={"assignments": src("failed")})),
        snap(
            "2026-10-10T00:00:00+00:00",
            course_entry("1", states={"assignments": src("not_requested")}),
        ),
        snap("2026-10-20T00:00:00+00:00", course_entry("2")),
    ]
    (record,) = jsearch(files(tmp_path, *docs), "--source", "assignments")["results"]
    assert {u["order"]: u["state"] for u in record["unobserved_in"]} == {
        2: "not_found_boundary_evidence",
        3: "not_found_insufficient_evidence",
        4: "source_failed",
        5: "source_not_requested",
        6: "course_not_present",
    }
    assert jsearch(files(tmp_path, *docs), "--source", "assignments")["has_uncertainty"] is True


def test_snapshot_coverage_and_absent_courses_are_reported(tmp_path: Path) -> None:
    docs = [
        snap(T1, course_entry("1", assignments=[asg("55", "Research")]), course_entry("2")),
        snap(T2, course_entry("1", states={"grades": src("failed")})),
    ]
    payload = jsearch(files(tmp_path, *docs), "--course", "1", "--course", "2")
    first, second = payload["snapshots"]
    assert first["coverage"]["assignments"]["read_ok"] == 2 and first["courses_absent"] == []
    assert second["courses_absent"] == ["2"] and second["coverage"]["grades"]["failed"] == 1
    assert second["coverage"]["assignments"]["unknown_completeness"] == 1


def test_no_matches_is_not_reported_as_absence(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    code, out, _ = hsearch(*paths, "--query", "zzzz")
    assert code == 0 and "does not prove the item never existed" in out
    assert jsearch(paths, query="zzzz")["summary"]["unique_records_matched"] == 0


# ------------------------------------------------------------------ filters, order, limits


def test_course_and_source_filters_and_limits_are_deterministic(tmp_path: Path) -> None:
    entries = [
        course_entry(
            str(c),
            assignments=[asg(str(k), f"Research {k}", cid=str(c)) for k in range(1, 4)],
            grades=[grade_row("Research g", cid=str(c))],
        )
        for c in (1, 2)
    ]
    paths = files(tmp_path, snap(T1, *entries), snap(T2, *entries))
    full = jsearch(paths)
    assert jsearch(paths) == full
    assert {r["course"]["id"] for r in jsearch(paths, "--course", "2")["results"]} == {"2"}
    assert {r["source"] for r in jsearch(paths, "--source", "assignments")["results"]} == {
        "assignments"
    }
    limited = jsearch(paths, "--limit", "3")
    assert (
        limited["results"] == full["results"][:3]
        and limited["summary"]["omitted_by_limit"] == len(full["results"]) - 3
    )
    ordering = [(r["course"]["id"], r["source"]) for r in full["results"]]
    assert ordering == sorted(
        ordering, key=lambda t: (int(t[0]), ("assignments", "grades", "announcements").index(t[1]))
    )


def test_files_are_ordered_by_instant_and_equal_instants_are_refused(tmp_path: Path) -> None:
    late = snap(T2, course_entry("1", assignments=[asg("55", "Research")]))
    early = snap(T1, course_entry("1"))
    payload = jsearch(files(tmp_path, late, early))
    assert [s["supplied_position"] for s in payload["snapshots"]] == [2, 1]
    assert payload["results"][0]["observed_in"] == [2]
    same_a, same_b = (
        snap("2026-09-01T00:00:00+00:00", course_entry("1")),
        snap("2026-09-01T10:00:00+10:00", course_entry("1")),
    )
    code, _, err = hsearch(*files(tmp_path, same_a, same_b), "--query", "x")
    assert code == 1 and "duplicate_timestamp" in err


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "args",
    [
        ["--query", ""],
        ["--query", "x" * 101],
        ["--query", f"a{RLO}b"],
        ["--query", "x", "--source", "quizzes"],
        ["--query", "x", "--source", "grades", "--source", "grades"],
        ["--query", "x", "--course", "abc"],
        ["--query", "x", "--course", "1", "--course", "1"],
        ["--query", "x", "--limit", "0"],
        ["--query", "x", "--limit", "201"],
        ["--query", "x", "--format", "html"],
        ["--query", "x", "--json", "--format", "markdown"],
        ["--query", "x", "--output", "r.exe"],
    ],
)
def test_invalid_options_exit_two_before_any_file_is_read(tmp_path: Path, args: list[str]) -> None:
    assert hsearch(str(tmp_path / "a.json"), str(tmp_path / "b.json"), *args)[0] == 2


@pytest.mark.parametrize("count", [1, 21])
def test_file_count_is_bounded_before_reading(tmp_path: Path, count: int) -> None:
    code, _, err = hsearch(*[str(tmp_path / f"{n}.json") for n in range(count)], "--query", "x")
    assert code == 2 and "between 2 and 20" in err


def test_invalid_oversized_and_symlinked_inputs_use_fixed_codes_without_paths(
    tmp_path: Path,
) -> None:
    good = files(tmp_path, snap(T1, course_entry("1")))[0]
    bad = tmp_path / "private-name.json"
    for payload, code in (
        (b"not json", "malformed_json"),
        (b'{"schema_version": 2}', "unsupported_schema"),
        (b"[]", "invalid_structure"),
    ):
        bad.write_bytes(payload)
        exit_code, out, err = hsearch(good, str(bad), "--query", "x")
        assert exit_code == 1 and out == "" and f"cannot search history: {code} (input 2)" in err
        assert "private-name" not in err and str(tmp_path) not in err
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    assert "file_too_large (input 2)" in hsearch(good, str(big), "--query", "x")[2]
    link = tmp_path / "link.json"
    try:
        os.symlink(good, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    assert "not_a_regular_file (input 2)" in hsearch(good, str(link), "--query", "x")[2]


def test_aggregate_bounds_and_match_cap_are_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = course_entry("1", assignments=[asg(str(n), f"Research {n}") for n in range(1, 6)])
    paths = files(tmp_path, snap(T1, entry), snap(T2, entry))
    monkeypatch.setattr("d2l_cli.snapshot_history.MAX_TOTAL_RECORDS", 5)
    assert "aggregate_too_large" in hsearch(*paths, "--query", "research")[2]
    monkeypatch.setattr("d2l_cli.snapshot_history.MAX_TOTAL_RECORDS", 400_000)
    monkeypatch.setattr(hs, "MAX_TRACKED_RECORDS", 2)
    code, _, err = hsearch(*paths, "--query", "research")
    assert code == 1 and "too_many_matches" in err
    monkeypatch.setattr(hs, "MAX_TRACKED_RECORDS", 20_000)
    monkeypatch.setattr(hs, "MAX_GRADE_OBSERVATIONS", 1)
    grades = course_entry("1", grades=[grade_row("Research a"), grade_row("Research b")])
    assert (
        "too_many_matches"
        in hsearch(*files(tmp_path, snap(T1, grades), snap(T2, grades)), "--query", "research")[2]
    )


def test_file_replaced_between_passes_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = course_entry("1", assignments=[asg("55", "Research")])
    paths = files(tmp_path, snap(T1, entry), snap(T2, entry))
    real = hs.load_snapshot_document
    calls = {"n": 0}

    def swapping(path: Path) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 3:  # first third-pass load
            write(Path(path), snap("2026-09-02T00:00:00+00:00", entry))
        return real(path)

    monkeypatch.setattr(hs, "load_snapshot_document", swapping)
    code, _, err = hsearch(*paths, "--query", "research")
    assert code == 1 and "file_changed" in err


# ------------------------------------------------------------------ safety and offline contract


def test_hostile_text_urls_and_markup_are_inert_everywhere(tmp_path: Path) -> None:
    hostile = f"research{RLO}[e](javascript:1)\x1b[31m <script>alert(1)</script> https://evil.example/p?token=1"
    entry = course_entry(
        "1",
        assignments=[asg("55", hostile)],
        grades=[grade_row(hostile)],
        notices=[notice("5", hostile, hostile)],
    )
    entry["course"]["code"] = hostile
    paths = files(tmp_path, snap(T1, entry), snap(T2, entry))
    for fmt in ("text", "markdown"):
        code, out, _ = hsearch(*paths, "--query", "research", "--format", fmt)
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out
    blob = json.dumps(jsearch(paths))
    assert RLO not in blob and "\\u001b" not in blob and "evil.example" not in blob


def test_json_stdout_is_pure_deterministic_and_never_echoes_the_query(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    code, out, _ = hsearch(*paths, "--query", "UniqueNeedleText", "--json")
    assert code == 0 and out.count("\n") == 1 and "uniqueneedletext" not in out.lower()
    payload = json.loads(out)
    assert payload["filters"]["query_applied"] is True and "query" not in payload["filters"]


def test_offline_isolation_unchanged_inputs_and_secure_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry = course_entry("1", assignments=[asg("55", "Research")])
    paths = files(tmp_path, snap(T1, entry), snap(T2, entry))

    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("network, credentials, config, browser or services were touched")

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
    for extra in (
        [],
        ["--json"],
        ["--format", "markdown"],
        ["--course", "1", "--source", "assignments"],
    ):
        assert hsearch(*paths, "--query", "research", *extra)[0] == 0
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()} == before
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    _, shown, _ = hsearch(*paths, "--query", "research", "--format", "markdown")
    assert list(work.iterdir()) == []
    assert (
        hsearch(*paths, "--query", "research", "--format", "markdown", "--output", "r.md")[0] == 0
    )
    assert (work / "r.md").read_text(encoding="utf-8") == shown
    assert (
        hsearch(*paths, "--query", "research", "--format", "markdown", "--output", "r.md")[0] != 0
    )
    source = Path(hs.__file__).read_text(encoding="utf-8")
    for name in (
        "credentials",
        "session_store",
        "auth_service",
        "browser_auth",
        "providers",
        "httpx",
    ):
        assert f"import {name}" not in source and f"{name} import" not in source


def test_existing_history_and_timeline_commands_are_unchanged(tmp_path: Path) -> None:
    entry = course_entry("1", assignments=[asg("55", "Research")])
    paths = files(tmp_path, snap(T1, entry), snap(T2, entry))
    history = json.loads(runner.invoke(cli.app, ["snapshot", "history", *paths, "--json"]).stdout)
    timeline = json.loads(
        runner.invoke(
            cli.app,
            [
                "snapshot",
                "timeline",
                *paths,
                "--course",
                "1",
                "--source",
                "assignments",
                "--id",
                "55",
                "--json",
            ],
        ).stdout
    )
    assert history["kind"] == "snapshot_history" and timeline["kind"] == "snapshot_record_timeline"


def test_twenty_snapshots_with_thousands_of_records_are_bounded_and_fast(tmp_path: Path) -> None:
    docs = []
    for n in range(20):
        entries = [
            course_entry(
                str(c),
                assignments=[
                    asg(str(k), f"Research task {k}" if k % 7 == 0 else f"Task {k}", cid=str(c))
                    for k in range(150)
                ],
                grades=[grade_row(f"Item {k}", cid=str(c)) for k in range(30)],
                notices=[
                    notice(str(k), f"N{k}", "research body" if k % 10 == 0 else "b", cid=str(c))
                    for k in range(50)
                ],
            )
            for c in range(1, 11)
        ]
        docs.append(snap(f"2026-09-{n + 1:02d}T00:00:00+00:00", *entries))
    paths = files(tmp_path, *docs)
    started = time.perf_counter()
    code, out, _ = hsearch(*paths, "--query", "research", "--json", "--limit", "200")
    elapsed = time.perf_counter() - started
    payload = json.loads(out)
    assert code == 0 and elapsed < 60 and len(out) < 2_000_000
    assert payload["summary"]["unique_records_matched"] == 10 * (len(range(0, 150, 7)) + 5)
    assert payload["summary"]["returned_results"] == 200
