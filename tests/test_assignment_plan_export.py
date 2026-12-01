"""`assignments plan`: per-course workload lines and safe report export (existing exporter only)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pytest

from d2l_cli import cli, report_export
from d2l_cli.client.errors import ProviderEndpointChangedError
from d2l_cli.models.assignment import Assignment
from tests.test_academic_views_cli import Auth, Reader, build, course, run

BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


def a(aid: str, cid: str, name: str, due: datetime | None = None) -> Assignment:
    return Assignment(aid, cid, name, None, None, due)


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Reader:
    service, _, rdr = build([course("1", "ART100"), course("2", "BIO200")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.chdir(tmp_path)
    rdr.assignments["1"] = (
        a("10", "1", "Essay", datetime(2026, 12, 5, 23, 59)),
        a("11", "1", "Undated project"),
        a("12", "1", "Outline", datetime(2026, 12, 5, 9, 0)),
    )
    rdr.assignments["2"] = (a("20", "2", "Lab", datetime(2026, 12, 1, 8, 0)),)
    return rdr


def stable(text: str) -> str:
    return "\n".join(x for x in text.splitlines() if not x.startswith("Generated:"))


# ------------------------------------------------------------------ per-course workload


def test_course_grouping_shows_a_workload_line_per_course(reader: Reader) -> None:
    _, out, _ = run("assignments", "plan", "--group-by", "course")
    assert (
        "3 shown: 2 with a recognized displayed due date on 1 distinct date(s), "
        "1 with none (completeness unknown)." in out
    )
    assert (
        "1 shown: 1 with a recognized displayed due date on 1 distinct date(s), "
        "0 with none (completeness unknown)." in out
    )


def test_course_grouping_json_adds_counts_without_changing_existing_fields(reader: Reader) -> None:
    payload = json.loads(run("assignments", "plan", "--group-by", "course", "--json")[1])
    first = payload["groups"][0]
    assert (
        first["shown_item_count"],
        first["recognized_due_date_count"],
        first["unrecognized_due_date_count"],
        first["distinct_displayed_date_count"],
    ) == (3, 2, 1, 1)
    assert {"course", "source", "date_groups", "unrecognized_items"} <= set(first)
    by_date = json.loads(run("assignments", "plan", "--json")[1])
    assert "shown_item_count" not in by_date["groups"][0]  # date grouping is unchanged


def test_workload_line_counts_only_what_is_shown_and_never_claims_a_deadline(
    reader: Reader,
) -> None:
    _, out, _ = run("assignments", "plan", "--group-by", "course", "--limit", "1")
    # The limit keeps the earliest displayed date (BIO200, 2026-12-01) and drops ART100's rows.
    assert "1 shown: 1 with a recognized displayed due date" in out
    assert "0 shown: 0 with a recognized displayed due date" in out
    lowered = out.lower()
    assert "overdue" not in lowered.replace("labeled due, overdue or late", "")
    assert "due today" not in lowered


def test_a_failed_course_has_no_workload_line_and_is_not_called_empty(reader: Reader) -> None:
    reader.assignments["2"] = BROKEN
    _, out, _ = run("assignments", "plan", "--group-by", "course")
    assert "BIO200: read failed" in out and "not the same as empty" in out
    assert out.count("(completeness") == 1


def test_a_single_course_plan_reads_only_that_course(reader: Reader) -> None:
    code, out, _ = run("assignments", "plan", "--group-by", "course", "--course", "BIO200")
    assert code == 0 and "BIO200" in out and "ART100" not in out
    assert reader.calls == [("assignments", "2")]


def test_zero_observed_items_in_a_read_course_is_reported_as_zero(reader: Reader) -> None:
    reader.assignments["2"] = ()
    _, out, _ = run("assignments", "plan", "--group-by", "course")
    assert "0 shown: 0 with a recognized displayed due date" in out
    assert "No assignments shown for this course." in out


# ------------------------------------------------------------------ export


@pytest.mark.parametrize(
    ("args", "name"),
    [
        ([], "plan.txt"),
        (["--format", "markdown"], "plan.md"),
        (["--group-by", "course", "--format", "markdown"], "by-course.md"),
        (["--json"], "plan.json"),
    ],
)
def test_exported_file_matches_the_in_memory_renderer(
    reader: Reader, tmp_path: Path, args: list[str], name: str
) -> None:
    _, shown, _ = run("assignments", "plan", *args)
    code, out, err = run("assignments", "plan", *args, "--output", name)
    assert code == 0 and out == "" and "Wrote " in err and "academic records" in err
    exported = (tmp_path / name).read_text(encoding="utf-8")
    if "--json" in args:
        a1, a2 = json.loads(exported), json.loads(shown)
        a1.pop("generated_at"), a2.pop("generated_at")
        assert a1 == a2
    else:
        assert stable(exported) == stable(shown)


def test_nothing_is_written_without_output_and_export_adds_no_reads(
    reader: Reader, tmp_path: Path
) -> None:
    run("assignments", "plan")
    assert list(tmp_path.iterdir()) == []
    baseline = list(reader.calls)
    reader.calls.clear()
    run("assignments", "plan", "--output", "p.txt")
    assert reader.calls == baseline == [("assignments", "1"), ("assignments", "2")]


def test_existing_file_is_never_overwritten(reader: Reader, tmp_path: Path) -> None:
    (tmp_path / "plan.md").write_text("keep me", encoding="utf-8")
    code, _, err = run("assignments", "plan", "--format", "markdown", "--output", "plan.md")
    assert code == 2 and "destination_exists" in err
    assert (tmp_path / "plan.md").read_text(encoding="utf-8") == "keep me"
    assert reader.calls == []  # refused before any provider read


@pytest.mark.parametrize(
    "name",
    [
        "../x.md",
        "con.md",
        "nul.txt",
        "r.exe",
        "nodir/r.md",
        "\\\\server\\share\\r.md",
        "r.md.",
        "a:b.md",
    ],
)
def test_unsafe_destinations_fail_before_credentials_or_provider(
    reader: Reader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("must not reach credentials")

    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    code, out, err = run("assignments", "plan", "--format", "markdown", "--output", name)
    assert code == 2 and out == "" and "--output rejected" in err
    assert reader.calls == [] and list(tmp_path.iterdir()) == []


def test_format_and_extension_must_agree(reader: Reader, tmp_path: Path) -> None:
    assert run("assignments", "plan", "--json", "--output", "p.md")[0] == 2
    assert run("assignments", "plan", "--format", "markdown", "--output", "p.json")[0] == 2
    assert list(tmp_path.iterdir()) == []


def test_symlink_and_junction_destinations_are_refused(reader: Reader, tmp_path: Path) -> None:
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "linked"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this host")
    code, _, err = run("assignments", "plan", "--output", "linked/p.txt")
    assert code == 2 and "--output rejected" in err and list(target.iterdir()) == []


def test_write_failure_reports_a_fixed_code_and_leaves_nothing(
    reader: Reader, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def failing_fsync(_: int) -> None:
        raise OSError("super secret OS message")

    monkeypatch.setattr(report_export.os, "fsync", failing_fsync)
    code, out, err = run("assignments", "plan", "--output", "p.txt")
    assert code == 1 and "write_failed" in err and "secret" not in err + out
    assert list(tmp_path.iterdir()) == []


def test_total_failure_writes_no_file_and_partial_failure_is_exported_as_partial(
    reader: Reader, tmp_path: Path
) -> None:
    reader.assignments["2"] = BROKEN
    code, _, _ = run("assignments", "plan", "--json", "--output", "partial.json")
    assert code == 0
    exported = json.loads((tmp_path / "partial.json").read_text(encoding="utf-8"))
    assert exported["partial"] is True
    assert {c["course"]["id"]: c["source"]["status"] for c in exported["courses"]} == {
        "1": "success",
        "2": "failed",
    }
    assert "private.example" not in json.dumps(exported)
    reader.assignments["1"] = BROKEN
    code, _, err = run("assignments", "plan", "--json", "--output", "total.json")
    assert code == 1 and "no report written" in err and not (tmp_path / "total.json").exists()


def test_unicode_titles_are_exported_as_utf_8_regardless_of_console_encoding(
    reader: Reader, tmp_path: Path
) -> None:
    reader.assignments["1"] = (a("10", "1", "Résumé 提出 ✓", datetime(2026, 12, 5, 9, 0)),)
    code, _, _ = run("assignments", "plan", "--format", "markdown", "--output", "u.md")
    assert code == 0
    raw = (tmp_path / "u.md").read_bytes()
    assert "Résumé 提出 ✓".encode() in raw and not raw.startswith(b"\xef\xbb\xbf")


def test_large_plan_export_is_bounded(reader: Reader, tmp_path: Path) -> None:
    reader.assignments["1"] = tuple(
        a(str(1000 + k), "1", "T" * 400 + str(k), datetime(2026, 12, 1 + k % 28, k % 24))
        for k in range(500)
    )
    code, _, _ = run("assignments", "plan", "--format", "markdown", "--output", "big.md")
    assert code == 0 and (tmp_path / "big.md").stat().st_size < 2 * 1024 * 1024
