# ruff: noqa: E501  (fixtures and expected report lines are asserted verbatim)
"""`snapshot timeline`: one record across saved snapshots; evidence states, offline, bounds."""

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
from d2l_cli import snapshot_timeline as tl
from tests.test_snapshot_compare import (
    BOUNDARY,
    course_entry,
    grade_row,
    notice,
    snapshot,
    src,
    write,
)

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
T1, T2, T3, T4 = (f"2026-{m}-01T00:00:00+00:00" for m in ("09", "10", "11", "12"))


def asg(
    aid: str,
    name: str,
    due: str | None = None,
    status: str | None = None,
    score: str | None = None,
    cid: str = "1",
) -> dict[str, Any]:
    return {
        "id": aid,
        "course_id": cid,
        "name": name,
        "submission_status": status,
        "score": score,
        "due_date": due,
    }


def snap(stamp: str, *courses: dict[str, Any]) -> dict[str, Any]:
    return snapshot(*courses, stamp=stamp)


def timeline(*args: str) -> tuple[int, str, str]:
    result = runner.invoke(cli.app, ["snapshot", "timeline", *args])
    return result.exit_code, result.stdout, result.stderr


def jt(
    paths: list[str], *extra: str, source: str = "assignments", rid: str = "55"
) -> dict[str, Any]:
    code, out, err = timeline(
        *paths, "--course", "1", "--source", source, "--id", rid, "--json", *extra
    )
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


def files(tmp_path: Path, *docs: dict[str, Any]) -> list[str]:
    return [str(write(tmp_path / f"s{i}.json", d)) for i, d in enumerate(docs, start=1)]


def states(payload: dict[str, Any]) -> list[str]:
    return [o["state"] for o in payload["observations"]]


def results(payload: dict[str, Any]) -> list[str]:
    return [t["result"] for t in payload["transitions"]]


# ------------------------------------------------------------------ observed records


def test_two_snapshots_with_one_unchanged_assignment(tmp_path: Path) -> None:
    entry = course_entry("1", assignments=[asg("55", "Paper", "2026-09-20T09:00:00")])
    payload = jt(files(tmp_path, snap(T1, entry), snap(T2, entry)))
    assert payload["kind"] == "snapshot_record_timeline" and payload["schema_version"] == 1
    assert states(payload) == ["observed", "observed"] and results(payload) == ["unchanged"]
    assert payload["summary"]["observed_field_changes"] == 0 and payload["has_uncertainty"] is False
    assert payload["offline"] is True and payload["origin_verified"] is False


def test_three_snapshots_with_one_changed_assignment_show_old_and_new_displayed_values(
    tmp_path: Path,
) -> None:
    docs = [
        snap(
            T1,
            course_entry(
                "1", assignments=[asg("55", "Paper", "2026-09-20T09:00:00", "Not submitted", "-")]
            ),
        ),
        snap(
            T2,
            course_entry(
                "1", assignments=[asg("55", "Paper", "2026-10-05T09:00:00", "Not submitted", "-")]
            ),
        ),
        snap(
            T3,
            course_entry(
                "1", assignments=[asg("55", "Paper", "2026-10-05T09:00:00", "Submitted", "9/10")]
            ),
        ),
    ]
    paths = files(tmp_path, *docs)
    payload = jt(paths)
    assert results(payload) == ["changed", "changed"]
    first, second = payload["transitions"]
    assert first["changes"] == [
        {"field": "due_date", "old": "2026-09-20T09:00:00", "new": "2026-10-05T09:00:00"}
    ]
    assert {c["field"] for c in second["changes"]} == {"submission_status", "score"}
    assert payload["summary"]["observed_field_changes"] == 3
    _, text, _ = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert "Displayed due date changed: 2026-09-20T09:00:00 -> 2026-10-05T09:00:00" in text
    assert "Submission status changed: Not submitted -> Submitted" in text
    assert "Origin verified: no" in text and "not a verified Brightspace audit history" in text
    lowered = text.lower()
    for forbidden in ("overdue", "due today", "due soon", "late", "completed"):
        assert forbidden not in lowered.replace("calculated", "")


def test_same_record_changing_many_times_keeps_every_saved_observation(tmp_path: Path) -> None:
    dues = [
        "2026-09-20T09:00:00",
        "2026-10-05T09:00:00",
        "2026-10-12T09:00:00",
        "2026-10-19T09:00:00",
    ]
    docs = [
        snap(
            f"2026-09-{n + 1:02d}T00:00:00+00:00",
            course_entry("1", assignments=[asg("55", "P", due)]),
        )
        for n, due in enumerate(dues)
    ]
    payload = jt(files(tmp_path, *docs))
    assert payload["snapshot_count"] == 4 and payload["transition_count"] == 3
    assert payload["summary"]["observed_field_changes"] == 3
    assert [o["record"]["due_date"] for o in payload["observations"]] == dues


def test_newly_observed_record_is_not_called_created(tmp_path: Path) -> None:
    docs = [
        snap(T1, course_entry("1")),
        snap(T2, course_entry("1", assignments=[asg("55", "Paper")])),
    ]
    paths = files(tmp_path, *docs)
    payload = jt(paths)
    assert (
        results(payload) == ["newly_observed"]
        and states(payload)[0] == "missing_insufficient_evidence"
    )
    _, text, _ = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert "not evidence the record was newly created" in text and "created in" not in text


# ------------------------------------------------------------------ announcements


def test_announcement_title_change_and_body_change_without_body_disclosure(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", notices=[notice("55", "Welcome", "first secret body")]))
    b = snap(T2, course_entry("1", notices=[notice("55", "Welcome back", "second secret body")]))
    paths = files(tmp_path, a, b)
    payload = jt(paths, source="announcements")
    (t,) = payload["transitions"]
    assert {c["field"] for c in t["changes"]} == {"title", "body"}
    body = next(c for c in t["changes"] if c["field"] == "body")
    assert body == {"field": "body", "changed": True}  # no values
    assert payload["observations"][0]["record"] == {"title": "Welcome", "body_present": True}
    for text in (
        json.dumps(payload),
        timeline(*paths, "--course", "1", "--source", "announcements", "--id", "55")[1],
    ):
        assert "secret body" not in text and "detail" not in text.lower().replace(
            "detail references", ""
        )


# ------------------------------------------------------------------ absence and evidence states


def test_missing_with_strongest_boundary_evidence_is_not_observed_not_deleted(
    tmp_path: Path,
) -> None:
    proven = {"assignments": src(completeness=BOUNDARY)}
    a = snap(T1, course_entry("1", assignments=[asg("55", "Paper")], states=proven))
    b = snap(T2, course_entry("1", states=proven))
    paths = files(tmp_path, a, b)
    payload = jt(paths)
    assert states(payload) == ["observed", "not_observed"] and results(payload) == ["not_observed"]
    _, text, _ = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert "not proof of deletion" in text
    assert "was deleted" not in text and "is deleted" not in text and "were deleted" not in text


def test_missing_with_unknown_completeness_is_insufficient_evidence(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[asg("55", "Paper")]))
    b = snap(T2, course_entry("1"))
    payload = jt(files(tmp_path, a, b))
    assert states(payload) == ["observed", "missing_insufficient_evidence"]
    assert results(payload) == ["unknown_due_to_incomplete_source"]
    assert payload["has_uncertainty"] is True and payload["summary"]["missing_snapshots"] == 1


def test_source_failed_and_not_requested_and_course_absent_stay_distinct(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[asg("55", "Paper")]))
    failed = snap(T2, course_entry("1", states={"assignments": src("failed")}))
    unrequested = snap(T3, course_entry("1", states={"assignments": src("not_requested")}))
    absent = snap(T4, course_entry("2"))
    payload = jt(files(tmp_path, a, failed, unrequested, absent))
    assert states(payload) == [
        "observed",
        "source_failed",
        "source_not_requested",
        "course_not_present",
    ]
    assert (
        payload["observations"][1]["source_state"]["error_code"] == "ProviderEndpointChangedError"
    )
    assert payload["observations"][3]["source_state"] is None
    assert (
        results(payload)[0] == "incomparable"
        and payload["transitions"][0]["reason"] == "source_failed"
    )
    assert results(payload)[1] == "incomparable"
    assert results(payload)[2] == "course_only_in_older"
    assert payload["summary"]["unavailable_snapshots"] == 3


def test_duplicate_provider_record_id_is_ambiguous_and_never_compared(tmp_path: Path) -> None:
    a = snap(T1, course_entry("1", assignments=[asg("55", "A"), asg("55", "B")]))
    b = snap(T2, course_entry("1", assignments=[asg("55", "C")]))
    payload = jt(files(tmp_path, a, b))
    assert (
        states(payload) == ["ambiguous", "observed"]
        and payload["observations"][0]["record"] is None
    )
    assert payload["observations"][0]["match_count"] == 2
    assert results(payload) == ["ambiguous"] and payload["has_uncertainty"] is True


def test_disappearance_followed_by_reappearance_reports_only_saved_observations(
    tmp_path: Path,
) -> None:
    docs = [
        snap(T1, course_entry("1", assignments=[asg("55", "Paper", "2026-09-20T09:00:00")])),
        snap(T2, course_entry("1")),
        snap(T3, course_entry("1", assignments=[asg("55", "Paper", "2026-11-01T09:00:00")])),
    ]
    paths = files(tmp_path, *docs)
    payload = jt(paths)
    assert states(payload) == ["observed", "missing_insufficient_evidence", "observed"]
    assert results(payload) == ["unknown_due_to_incomplete_source", "newly_observed"]
    assert payload["summary"]["reappeared_after_gap"] is True
    _, text, _ = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert "observed again after a gap; what happened in between is unknown" in text


def test_a_record_never_observed_is_reported_without_claiming_it_does_not_exist(
    tmp_path: Path,
) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    payload = jt(paths)
    assert set(states(payload)) == {"missing_insufficient_evidence"}
    assert results(payload) == ["not_present_in_either"]
    _, text, _ = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert "does not prove it does not exist" in text


# ------------------------------------------------------------------ ordering and input rules


def test_files_are_ordered_by_instant_not_by_name_or_argument_order(tmp_path: Path) -> None:
    early = snap("2026-09-01T09:00:00+10:00", course_entry("1", assignments=[asg("55", "P", "d1")]))
    late = snap("2026-09-01T00:30:00+00:00", course_entry("1", assignments=[asg("55", "P", "d2")]))
    payload = jt(
        files(tmp_path, late, early)
    )  # supplied late first; offsets reverse the text order
    assert [o["supplied_position"] for o in payload["observations"]] == [2, 1]
    assert [o["record"]["due_date"] for o in payload["observations"]] == ["d1", "d2"]


def test_duplicate_instants_naive_timestamps_and_bad_inputs_use_fixed_codes(tmp_path: Path) -> None:
    same_a = snap("2026-09-01T00:00:00+00:00", course_entry("1"))
    same_b = snap("2026-09-01T10:00:00+10:00", course_entry("1"))
    args = ("--course", "1", "--source", "assignments", "--id", "55")
    assert "duplicate_timestamp" in timeline(*files(tmp_path, same_a, same_b), *args)[2]
    naive = snap("2026-10-01T00:00:00", course_entry("1"))
    code, _, err = timeline(*files(tmp_path, same_a, naive), *args)
    assert code == 1 and "invalid_timestamp (input 2)" in err
    good = files(tmp_path, snap(T1, course_entry("1")))[0]
    bad = tmp_path / "private-name.json"
    for payload, expected in (
        (b"not json", "malformed_json"),
        (b'{"schema_version": 2}', "unsupported_schema"),
    ):
        bad.write_bytes(payload)
        code, out, err = timeline(good, str(bad), *args)
        assert code == 1 and out == "" and f"cannot build timeline: {expected} (input 2)" in err
        assert "private-name" not in err and str(tmp_path) not in err


def test_oversized_and_symlinked_inputs_are_refused(tmp_path: Path) -> None:
    good = files(tmp_path, snap(T1, course_entry("1")))[0]
    args = ("--course", "1", "--source", "assignments", "--id", "55")
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (5 * 1024 * 1024 + 1))
    assert "file_too_large (input 2)" in timeline(good, str(big), *args)[2]
    link = tmp_path / "link.json"
    try:
        os.symlink(good, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    assert "not_a_regular_file (input 2)" in timeline(good, str(link), *args)[2]


def test_file_replaced_between_passes_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    real = tl.load_snapshot_document
    calls = {"n": 0}

    def swapping(path: Path) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:  # first second-pass load (pass one uses the history loader)
            write(Path(path), snap("2026-09-02T00:00:00+00:00", course_entry("1")))
        return real(path)

    monkeypatch.setattr(tl, "load_snapshot_document", swapping)
    code, _, err = timeline(*paths, "--course", "1", "--source", "assignments", "--id", "55")
    assert code == 1 and "file_changed" in err


# ------------------------------------------------------------------ selection validation


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--course", "abc", "--source", "assignments", "--id", "5"], "--course must be a numeric"),
        (["--course", "1", "--source", "assignments", "--id", "5x"], "--id must be a numeric"),
        (["--course", "1", "--source", "assignments", "--id", ""], "--id must be a numeric"),
        (["--course", "1", "--source", "quizzes", "--id", "5"], "--source must be assignments"),
    ],
)
def test_invalid_selection_exits_two_before_any_file_is_read(
    tmp_path: Path, extra: list[str], message: str
) -> None:
    code, _, err = timeline(str(tmp_path / "a.json"), str(tmp_path / "b.json"), *extra)
    assert code == 2 and message in err


def test_grade_items_cannot_be_traced(tmp_path: Path) -> None:
    code, out, err = timeline(
        str(tmp_path / "a.json"),
        str(tmp_path / "b.json"),
        "--course",
        "1",
        "--source",
        "grades",
        "--id",
        "1",
    )
    assert code == 2 and out == "" and "no provider identity" in err
    # A grade label present in the files never becomes an identity.
    docs = [
        snap(T1, course_entry("1", grades=[grade_row("Quiz", "8/10")])),
        snap(T2, course_entry("1")),
    ]
    paths = files(tmp_path, *docs)
    assert timeline(*paths, "--course", "1", "--source", "grades", "--id", "1")[0] == 2


@pytest.mark.parametrize("count", [1, 21])
def test_file_count_is_bounded_before_reading(tmp_path: Path, count: int) -> None:
    names = [str(tmp_path / f"{n}.json") for n in range(count)]
    code, _, err = timeline(*names, "--course", "1", "--source", "assignments", "--id", "5")
    assert code == 2 and "between 2 and 20" in err


def test_invalid_format_combinations_exit_two(tmp_path: Path) -> None:
    paths = [str(tmp_path / "a.json"), str(tmp_path / "b.json")]
    base = ("--course", "1", "--source", "assignments", "--id", "5")
    assert timeline(*paths, *base, "--json", "--format", "markdown")[0] == 2
    assert timeline(*paths, *base, "--format", "html")[0] == 2
    assert timeline(*paths, *base, "--output", "r.exe")[0] == 2


# ------------------------------------------------------------------ text safety


def test_hostile_titles_urls_and_markup_are_inert_in_text_markdown_and_json(tmp_path: Path) -> None:
    hostile = (
        f"x{RLO}[e](javascript:1)\x1b[31m <script>alert(1)</script> https://evil.example/p?token=1"
    )
    entry = course_entry("1", assignments=[asg("55", hostile, hostile, hostile, hostile)])
    entry["course"]["code"] = hostile
    entry["course"]["name"] = hostile
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, entry))
    args = ("--course", "1", "--source", "assignments", "--id", "55")
    for fmt in ("text", "markdown"):
        code, out, _ = timeline(*paths, *args, "--format", fmt)
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out
    blob = json.dumps(jt(paths))
    assert RLO not in blob and "\\u001b" not in blob and "evil.example" not in blob


def test_json_stdout_is_pure_and_deterministic(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    code, out, _ = timeline(
        *paths, "--course", "1", "--source", "assignments", "--id", "55", "--json"
    )
    assert code == 0 and out.count("\n") == 1 and json.loads(out) == jt(paths)


def test_json_contract_fields(tmp_path: Path) -> None:
    entry = course_entry("1", assignments=[asg("55", "P", "d")])
    payload = jt(files(tmp_path, snap(T1, entry), snap(T2, entry)))
    assert set(payload) == {
        "schema_version",
        "kind",
        "offline",
        "origin_verified",
        "origin_note",
        "evidence_note",
        "timeline_note",
        "record",
        "snapshot_count",
        "observations",
        "transition_count",
        "transitions",
        "summary",
        "has_uncertainty",
    }
    assert payload["record"]["identity"].startswith("course id + provider record id")
    assert set(payload["observations"][0]) == {
        "order",
        "supplied_position",
        "generated_at",
        "partial",
        "state",
        "course",
        "source_state",
        "record",
        "match_count",
    }
    assert set(payload["transitions"][0]) == {
        "index",
        "from_order",
        "to_order",
        "result",
        "reason",
        "changes",
        "note",
    }


# ------------------------------------------------------------------ offline contract


def test_timeline_is_offline_credential_free_and_leaves_inputs_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(
        tmp_path,
        snap(T1, course_entry("1", assignments=[asg("55", "P")])),
        snap(T2, course_entry("1", assignments=[asg("55", "P2")])),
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
    args = ("--course", "1", "--source", "assignments", "--id", "55")
    for extra in ([], ["--json"], ["--format", "markdown"]):
        assert timeline(*paths, *args, *extra)[0] == 0
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()} == before


def test_the_module_imports_no_provider_or_credential_code() -> None:
    source = Path(tl.__file__).read_text(encoding="utf-8")
    for name in ("credentials", "session_store", "auth_service", "browser_auth", "client", "httpx"):
        assert f"import {name}" not in source and f"{name} import" not in source


def test_secure_export_matches_the_report_and_never_overwrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    args = ("--course", "1", "--source", "assignments", "--id", "55")
    _, shown, _ = timeline(*paths, *args, "--format", "markdown")
    assert list(work.iterdir()) == []
    code, _, err = timeline(*paths, *args, "--format", "markdown", "--output", "t.md")
    assert code == 0 and "Wrote " in err and (work / "t.md").read_text(encoding="utf-8") == shown
    assert timeline(*paths, *args, "--format", "markdown", "--output", "t.md")[0] != 0
    assert timeline(*paths, *args, "--output", "../escape.txt")[0] == 2


def test_history_and_comparison_commands_are_unchanged(tmp_path: Path) -> None:
    paths = files(tmp_path, snap(T1, course_entry("1")), snap(T2, course_entry("1")))
    history = json.loads(runner.invoke(cli.app, ["snapshot", "history", *paths, "--json"]).stdout)
    compare = json.loads(runner.invoke(cli.app, ["snapshot", "compare", *paths, "--json"]).stdout)
    assert history["kind"] == "snapshot_history" and compare["kind"] == "snapshot_comparison"


# ------------------------------------------------------------------ scale


def test_twenty_large_snapshots_trace_one_record_quickly(tmp_path: Path) -> None:
    docs = []
    for n in range(20):
        entries = [
            course_entry(
                str(c),
                assignments=[
                    asg(str(k), f"Task {k}", f"2026-12-{1 + (k + n) % 28:02d}T09:00:00", cid=str(c))
                    for k in range(150)
                ],
                notices=[notice(str(k), f"N{k}", "b" * 30, cid=str(c)) for k in range(50)],
            )
            for c in range(1, 11)
        ]
        docs.append(snap(f"2026-09-{n + 1:02d}T00:00:00+00:00", *entries))
    paths = files(tmp_path, *docs)
    started = time.perf_counter()
    code, out, _ = timeline(
        *paths, "--course", "3", "--source", "assignments", "--id", "77", "--json"
    )
    elapsed = time.perf_counter() - started
    payload = json.loads(out)
    assert code == 0 and payload["snapshot_count"] == 20 and payload["transition_count"] == 19
    assert set(states(payload)) == {"observed"} and elapsed < 30 and len(out) < 100_000
