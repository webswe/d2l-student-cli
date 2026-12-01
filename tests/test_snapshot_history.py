"""`snapshot history`: ordering, evidence, offline isolation and bounds; fictional data only."""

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
from d2l_cli import snapshot_history as sh
from tests.test_snapshot_compare import (
    BOUNDARY,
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
T1, T2, T3 = "2026-09-01T00:00:00+00:00", "2026-10-15T00:00:00+00:00", "2026-11-30T00:00:00+00:00"


def history(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(cli.app, ["snapshot", "history", *args])
    return result.exit_code, result.stdout, result.stderr


def jhistory(*args: str) -> dict[str, Any]:
    code, out, err = history(*args, "--json")
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


def files(tmp_path: Path, *docs: dict[str, Any]) -> list[str]:
    return [str(write(tmp_path / f"s{i}.json", d)) for i, d in enumerate(docs, start=1)]


def snap(stamp: str, *courses: dict[str, Any]) -> dict[str, Any]:
    return snapshot(*courses, stamp=stamp)


# ------------------------------------------------------------------ ordering and shape


def test_two_snapshots_make_one_transition(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW1")]))
    b = snap(T2, course_entry("1", assignments=[assignment("1", "HW1"), assignment("2", "HW2")]))
    payload = jhistory(*files(tmp_path, a, b))
    assert payload["kind"] == "snapshot_history" and payload["schema_version"] == 1
    assert payload["snapshot_count"] == 2 and payload["transition_count"] == 1
    assert payload["transitions"][0]["by_source"]["assignments"]["newly_observed"] == 1
    assert payload["period"] == {"oldest_generated_at": T1, "newest_generated_at": T2}


def test_three_snapshots_are_ordered_by_generated_at_not_by_argument_or_file_name(
    tmp_path: Path,
) -> None:
    early = snap(T1, course_entry("1", assignments=[assignment("1", "HW")]))
    mid = snap(T2, course_entry("1", assignments=[assignment("1", "HW", "2026-12-01T09:00:00")]))
    late = snap(T3, course_entry("1", assignments=[assignment("1", "HW", "2026-12-05T09:00:00")]))
    paths = files(tmp_path, late, early, mid)  # supplied late, early, mid
    payload = jhistory(*paths)
    assert [s["generated_at"] for s in payload["snapshots"]] == [T1, T2, T3]
    assert [s["supplied_position"] for s in payload["snapshots"]] == [2, 3, 1]
    assert [t["old"]["generated_at"] for t in payload["transitions"]] == [T1, T2]
    assert payload["transition_count"] == 2


def test_instants_not_strings_decide_order_across_offsets(tmp_path: Path) -> None:
    later = snap("2026-09-01T09:00:00+10:00", course_entry("1"))  # 2026-08-31T23:00Z
    earlier_by_text = snap("2026-09-01T00:30:00+00:00", course_entry("1"))
    payload = jhistory(*files(tmp_path, earlier_by_text, later))
    assert payload["snapshots"][0]["generated_at"] == "2026-09-01T09:00:00+10:00"


def test_duplicate_timestamps_are_refused_even_across_offsets(tmp_path: Path) -> None:
    a = snap("2026-09-01T00:00:00+00:00", course_entry("1"))
    b = snap("2026-09-01T10:00:00+10:00", course_entry("1"))  # the same instant
    code, out, err = history(*files(tmp_path, a, b))
    assert code == 1 and out == "" and "cannot build history: duplicate_timestamp" in err


@pytest.mark.parametrize("stamp", ["2026-09-01T00:00:00", "yesterday", "", "2026-13-40T00:00:00Z"])
def test_invalid_or_naive_timestamps_are_refused(tmp_path: Path, stamp: str) -> None:
    good = snap(T1, course_entry("1"))
    bad = snap(T2, course_entry("1"))
    bad["generated_at"] = stamp
    code, _, err = history(*files(tmp_path, good, bad))
    assert code == 1 and "invalid_timestamp (input 2)" in err


def test_the_same_file_twice_is_a_duplicate_timestamp(tmp_path: Path) -> None:
    path = files(tmp_path, snap(T1, course_entry("1")))[0]
    assert "duplicate_timestamp" in history(path, path)[2]


# ------------------------------------------------------------------ evidence


def test_identical_and_unchanged_snapshots_report_no_differences(tmp_path: Path) -> None:
    entry = course_entry("1", assignments=[assignment("1", "HW")])
    payload = jhistory(*files(tmp_path, snap(T1, entry), snap(T2, entry), snap(T3, entry)))
    assert [t["differences_observed"] for t in payload["transitions"]] == [0, 0]
    assert payload["has_uncertainty"] is False
    _, out, _ = history(*files(tmp_path, snap(T1, entry), snap(T2, entry)))
    assert "Observed differences: 0" in out


def test_assignment_field_changes_name_the_fields_but_never_print_values(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW", "2026-02-01T09:00:00")]))
    b = snap(T2, course_entry("1", assignments=[assignment("1", "HW", "2026-02-03T09:00:00")]))
    paths = files(tmp_path, a, b)
    payload = jhistory(*paths)
    (event,) = payload["transitions"][0]["changes"]
    assert event["status"] == "changed" and event["fields"] == ["due_date"]
    for text in (history(*paths)[1], json.dumps(payload)):
        assert "2026-02-03" not in text and "2026-02-01" not in text


def test_missing_assignment_is_unknown_without_boundary_evidence_and_never_deleted(
    tmp_path: Path,
) -> None:
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW")]))
    b = snap(T2, course_entry("1"))
    payload = jhistory(*files(tmp_path, a, b))
    t = payload["transitions"][0]
    assert t["by_status"]["unknown_due_to_incomplete_source"] == 1
    assert t["by_status"]["not_observed"] == 0 and t["differences_observed"] == 0
    assert payload["has_uncertainty"] is True
    _, out, _ = history(*files(tmp_path, a, b))
    assert "Missing without proof of removal" in out and "deleted" not in out.replace(
        "not proof of deletion", ""
    )


def test_missing_assignment_is_not_observed_only_with_boundary_evidence_on_both_sides(
    tmp_path: Path,
) -> None:
    proven = {"assignments": src(completeness=BOUNDARY)}
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW")], states=proven))
    b = snap(T2, course_entry("1", states=proven))
    t = jhistory(*files(tmp_path, a, b))["transitions"][0]
    assert t["by_status"]["not_observed"] == 1 and t["differences_observed"] == 1


def test_displayed_grade_change_and_duplicate_labels(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", grades=[grade_row("Quiz", "7/10"), grade_row("Lab", "5/5")]))
    b = snap(T2, course_entry("1", grades=[grade_row("Quiz", "8/10"), grade_row("Lab", "5/5")]))
    paths = files(tmp_path, a, b)
    t = jhistory(*paths)["transitions"][0]
    assert t["by_source"]["grades"]["changed"] == 1
    assert "8/10" not in history(*paths)[1] and "7/10" not in history(*paths)[1]
    dup_a = snap(T1, course_entry("1", grades=[grade_row("Quiz", "1"), grade_row("Quiz", "2")]))
    dup_b = snap(T2, course_entry("1", grades=[grade_row("Quiz", "3"), grade_row("Quiz", "4")]))
    t = jhistory(*files(tmp_path, dup_a, dup_b))["transitions"][0]
    assert t["by_status"]["ambiguous"] == 1 and t["by_source"]["grades"]["changed"] == 0
    assert t["contains_uncertainty"] is True


def test_announcements_are_matched_by_identity_and_bodies_never_appear(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", notices=[notice("5", "Hello", "secret body text")]))
    b = snap(
        T2,
        course_entry(
            "1",
            notices=[notice("5", "Hello", "secret body text"), notice("6", "New", "another body")],
        ),
    )
    paths = files(tmp_path, a, b)
    t = jhistory(*paths)["transitions"][0]
    assert t["by_source"]["announcements"]["newly_observed"] == 1
    for text in (history(*paths)[1], json.dumps(jhistory(*paths))):
        assert "secret body" not in text and "another body" not in text


def test_failed_and_unrequested_sources_are_incomparable_not_empty(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW")]))
    b = snap(
        T2,
        course_entry("1", states={"assignments": src("failed"), "grades": src("not_requested")}),
    )
    payload = jhistory(*files(tmp_path, a, b))
    t = payload["transitions"][0]
    reasons = {(e["source"], e["reason"]) for e in t["incomparable_sources"]}
    assert ("assignments", "source_failed") in reasons
    # A source requested on only one side is incomparable too (the engine's existing reason code).
    assert ("grades", "source_not_requested_in_both_exports") in reasons
    assert t["by_status"]["not_observed"] == 0 and payload["has_uncertainty"] is True
    assert payload["summary"]["incomparable_source_events"] == t["incomparable_source_count"]


def test_unknown_completeness_sets_uncertainty_only_through_real_evidence(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[assignment("1", "HW")]))
    b = snap(T2, course_entry("1", assignments=[assignment("1", "HW"), assignment("2", "New")]))
    payload = jhistory(*files(tmp_path, a, b))
    assert payload["transitions"][0]["differences_observed"] == 1
    assert payload["has_uncertainty"] is False  # additions are observed regardless of coverage


def test_a_course_present_in_only_one_snapshot_is_a_course_level_event(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1"))
    b = snap(T2, course_entry("1"), course_entry("2"))
    t = jhistory(*files(tmp_path, a, b))["transitions"][0]
    (event,) = t["changes"]
    assert event["source"] is None and event["presence"] == "only_in_newer"
    assert event["status"] == "newly_observed" and t["differences_observed"] == 1


# ------------------------------------------------------------------ counting honesty


def test_change_events_are_not_unique_records(tmp_path: Path) -> None:
    docs = [
        snap(T1, course_entry("1", assignments=[assignment("1", "HW", "2026-02-01T09:00:00")])),
        snap(T2, course_entry("1", assignments=[assignment("1", "HW", "2026-02-02T09:00:00")])),
        snap(T3, course_entry("1", assignments=[assignment("1", "HW", "2026-02-03T09:00:00")])),
    ]
    paths = files(tmp_path, *docs)
    summary = jhistory(*paths)["summary"]
    assert summary["change_events"]["changed"] == 2
    assert summary["unique_records_with_observed_changes"]["assignments"] == 1
    _, out, _ = history(*paths)
    assert "Change events (a record can appear in several transitions): changed 2" in out
    assert "Unique records with an observed change: assignments 1" in out


def test_unique_counts_flag_when_the_change_list_was_truncated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sh, "MAX_CHANGES_PER_TRANSITION", 2)
    a = snap(T1, course_entry("1"))
    b = snap(T2, course_entry("1", assignments=[assignment(str(n), f"A{n}") for n in range(1, 6)]))
    payload = jhistory(*files(tmp_path, a, b))
    assert payload["transitions"][0]["changes_omitted"] == 3
    assert payload["summary"]["unique_counts_cover_listed_changes_only"] is True
    assert payload["transitions"][0]["differences_observed"] == 5  # the digest is not truncated


# ------------------------------------------------------------------ filters


def test_course_and_source_filters_narrow_the_existing_comparison(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1"), course_entry("2"))
    b = snap(
        T2,
        course_entry("1", assignments=[assignment("1", "A")], grades=[grade_row("G", "1")]),
        course_entry("2", assignments=[assignment("2", "B", cid="2")]),
    )
    paths = files(tmp_path, a, b)
    assert jhistory(*paths)["transitions"][0]["differences_observed"] == 3
    only_course = jhistory(*paths, "--course", "2")
    assert only_course["transitions"][0]["differences_observed"] == 1
    assert only_course["filters"] == {
        "courses": ["2"],
        "sources": ["assignments", "grades", "announcements"],
    }
    only_source = jhistory(*paths, "--source", "grades")
    assert only_source["transitions"][0]["differences_observed"] == 1
    both = jhistory(*paths, "--course", "1", "--source", "assignments")
    assert both["transitions"][0]["differences_observed"] == 1
    _, out, _ = history(*paths, "--course", "1", "--source", "assignments")
    assert "Filters: courses 1; sources assignments." in out


@pytest.mark.parametrize(
    "args",
    [
        ["--course", "abc"],
        ["--course", "1", "--course", "1"],
        ["--source", "quizzes"],
        ["--source", "grades", "--source", "grades"],
        ["--format", "html"],
        ["--json", "--format", "markdown"],
        ["--output", "r.exe"],
    ],
)
def test_invalid_options_exit_two_before_any_file_is_read(tmp_path: Path, args: list[str]) -> None:
    missing = [str(tmp_path / "a.json"), str(tmp_path / "b.json")]
    assert history(*missing, *args)[0] == 2


@pytest.mark.parametrize("count", [0, 1, 21])
def test_snapshot_count_is_bounded_before_reading_contents(tmp_path: Path, count: int) -> None:
    names = [str(tmp_path / f"{n}.json") for n in range(count)]
    code, _, err = history(*names)
    assert code == 2
    if count:  # with no arguments Typer itself rejects the call before our check
        assert "between 2 and 20" in err


# ------------------------------------------------------------------ file validation


def test_invalid_inputs_fail_with_fixed_codes_and_the_input_position_only(tmp_path: Path) -> None:
    good = files(tmp_path, snap(T1, course_entry("1")))[0]
    bad = tmp_path / "secret-name.json"
    for payload, code in (
        (b"not json", "malformed_json"),
        (b"\xc3\x28", "invalid_encoding"),
        (b'{"schema_version": 2}', "unsupported_schema"),
        (b"[]", "invalid_structure"),
    ):
        bad.write_bytes(payload)
        exit_code, out, err = history(good, str(bad))
        assert exit_code == 1 and out == ""
        assert f"cannot build history: {code} (input 2)" in err
        assert "secret-name" not in err and str(tmp_path) not in err
    assert "file_unreadable (input 2)" in history(good, str(tmp_path / "missing.json"))[2]
    assert "not_a_regular_file (input 2)" in history(good, str(tmp_path))[2]


def test_oversized_and_symlinked_inputs_are_refused(tmp_path: Path) -> None:
    good = files(tmp_path, snap(T1, course_entry("1")))[0]
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    assert "file_too_large (input 2)" in history(good, str(big))[2]
    link = tmp_path / "link.json"
    try:
        os.symlink(good, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    assert "not_a_regular_file (input 2)" in history(good, str(link))[2]


def test_aggregate_record_bound_is_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sh, "MAX_TOTAL_RECORDS", 5)
    entry = course_entry("1", assignments=[assignment(str(n), f"A{n}") for n in range(4)])
    code, _, err = history(*files(tmp_path, snap(T1, entry), snap(T2, entry)))
    assert code == 1 and "aggregate_too_large" in err


def test_aggregate_byte_bound_is_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sh, "MAX_TOTAL_BYTES", 10)
    code, _, err = history(
        *files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    )
    assert code == 1 and "aggregate_too_large (input 1)" in err


def test_a_file_replaced_between_passes_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    real = sh.load_snapshot_document
    calls = {"n": 0}

    def swapping(path: Path) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 3:  # second pass, first file: pretend it was rewritten
            write(Path(path), snap("2026-09-02T00:00:00+00:00", course_entry("1")))
        return real(path)

    monkeypatch.setattr(sh, "load_snapshot_document", swapping)
    code, _, err = history(*paths)
    assert code == 1 and "file_changed" in err


# ------------------------------------------------------------------ offline contract


def test_history_is_offline_credential_free_and_leaves_inputs_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(
        tmp_path,
        snap(T1, course_entry("1", assignments=[assignment("1", "HW")])),
        snap(T2, course_entry("1", assignments=[assignment("1", "HW"), assignment("2", "N")])),
        snap(T3, course_entry("1")),
    )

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
        ["--course", "1", "--source", "grades"],
    ):
        assert history(*paths, *extra)[0] == 0
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()} == before


def test_the_module_imports_no_provider_or_credential_code() -> None:
    source = Path(sh.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "credentials",
        "session_store",
        "auth_service",
        "browser_auth",
        "client",
        "httpx",
    ):
        assert f"import {forbidden}" not in source and f"{forbidden} import" not in source


def test_nothing_is_written_without_output_and_export_matches_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    _, shown, _ = history(*paths, "--format", "markdown")
    assert list(work.iterdir()) == []
    assert history(*paths, "--format", "markdown", "--output", "h.md")[0] == 0
    assert (work / "h.md").read_text(encoding="utf-8") == shown
    assert history(*paths, "--format", "markdown", "--output", "h.md")[0] != 0  # no overwrite


# ------------------------------------------------------------------ output safety


def test_origin_and_evidence_limits_are_always_stated(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    payload = jhistory(*paths)
    assert payload["origin_verified"] is False and payload["offline"] is True
    assert "no provider-origin identifier" in payload["origin_note"]
    _, out, _ = history(*paths)
    assert "Same-origin continuity is not verified." in out
    assert "not an authoritative Brightspace audit record" in out
    assert "Nothing is inferred about the time between captures" in out


def test_hostile_saved_text_is_inert_in_text_markdown_and_json(tmp_path: Path) -> None:
    hostile = f"x{RLO}[e](javascript:1)\x1b[31m <script> https://evil.example/p"
    a = snap(T1, course_entry("1"))
    entry = course_entry("1", assignments=[assignment("1", hostile)])
    entry["course"]["code"] = hostile
    entry["course"]["name"] = hostile
    paths = files(tmp_path, a, snap(T2, entry))
    for fmt in ("text", "markdown"):
        code, out, _ = history(*paths, "--format", fmt)
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out
    blob = json.dumps(jhistory(*paths))
    assert RLO not in blob and "\\u001b" not in blob and "evil.example" not in blob


def test_json_stdout_is_pure_and_deterministic(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    code, out, _ = history(*paths, "--json")
    assert code == 0 and out.count("\n") == 1
    assert jhistory(*paths) == json.loads(out)


def test_existing_comparison_and_inspection_contracts_are_unchanged(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    compare = json.loads(runner.invoke(cli.app, ["snapshot", "compare", *paths, "--json"]).stdout)
    assert compare["kind"] == "snapshot_comparison" and compare["schema_version"] == 1
    inspect = json.loads(runner.invoke(cli.app, ["snapshot", "inspect", paths[0], "--json"]).stdout)
    assert inspect["kind"] == "snapshot_inspection" and "transitions" not in inspect


# ------------------------------------------------------------------ scale


def test_twenty_snapshots_with_thousands_of_records_are_bounded_and_fast(tmp_path: Path) -> None:
    docs = []
    for n in range(20):
        entries = [
            course_entry(
                str(c),
                assignments=[assignment(str(k), f"Task {k}", cid=str(c)) for k in range(100 + n)],
                grades=[grade_row(f"Item {k}", cid=str(c)) for k in range(60)],
                notices=[notice(str(k), f"N{k}", "b" * 40, cid=str(c)) for k in range(40)],
            )
            for c in range(1, 11)
        ]
        docs.append(snap(f"2026-09-{n + 1:02d}T00:00:00+00:00", *entries))
    paths = files(tmp_path, *docs)
    started = time.perf_counter()
    code, out, _ = history(*paths, "--json")
    elapsed = time.perf_counter() - started
    payload = json.loads(out)
    assert code == 0 and payload["transition_count"] == 19 and elapsed < 30
    assert len(out) < 6 * 1024 * 1024
    assert all(len(t["changes"]) <= sh.MAX_CHANGES_PER_TRANSITION for t in payload["transitions"])
    assert payload["summary"]["change_events"]["newly_observed"] == 19 * 10
