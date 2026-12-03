"""Offline snapshot comparison: fictional exports only; no network, no credentials."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli import snapshot_compare as sc
from d2l_cli.snapshot_compare import (
    CompareInputError,
    compare_snapshots,
    load_snapshot_document,
    validate_snapshot_document,
)

runner = CliRunner()
BOUNDARY = "below_page_size_boundary"


def src(status: str = "success", completeness: str | None = "unknown") -> dict[str, Any]:
    return {
        "status": status,
        "completeness": completeness if status == "success" else None,
        "error_code": None if status == "success" else "ProviderEndpointChangedError",
        "observed_row_count": None,
        "page_size_ceiling": None,
    }


def assignment(aid: str, name: str, due: str | None = None, cid: str = "1") -> dict[str, Any]:
    return {
        "id": aid,
        "course_id": cid,
        "name": name,
        "submission_status": None,
        "score": None,
        "due_date": due,
    }


def grade_row(label: str, grade: str | None = None, cid: str = "1") -> dict[str, Any]:
    return {
        "course_id": cid,
        "label": label,
        "displayed_points": None,
        "displayed_grade": grade,
        "displayed_weight": None,
        "feedback_availability": "unknown",
    }


def notice(nid: str, title: str, body: str | None = None, cid: str = "1") -> dict[str, Any]:
    return {
        "course_id": cid,
        "announcement_id": nid,
        "title": title,
        "body": body,
        "detail_reference": "/d2l/private/ignored",
    }


def course_entry(
    cid: str = "1",
    *,
    assignments: list[dict[str, Any]] | None = None,
    grades: list[dict[str, Any]] | None = None,
    notices: list[dict[str, Any]] | None = None,
    states: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sources = {"assignments": src(), "grades": src(), "announcements": src()}
    sources.update(states or {})
    return {
        "course": {"id": cid, "code": f"FIC{cid}", "name": f"Fictional Course {cid}"},
        "sources": sources,
        "assignments": assignments or [],
        "grade_items": grades or [],
        "announcements": notices or [],
    }


def snapshot(*courses: dict[str, Any], stamp: str = "2026-01-01T00:00:00+00:00") -> dict[str, Any]:
    partial = any(s["status"] == "failed" for c in courses for s in c["sources"].values())
    return {
        "schema_version": 1,
        "generated_at": stamp,
        "requested_sources": ["assignments", "grades", "announcements"],
        "successful_sources": [],
        "partial": partial,
        "service_calls": 4,
        "http_request_count": None,
        "courses": list(courses),
    }


def changes_of(result: dict[str, Any], cid: str = "1") -> list[dict[str, Any]]:
    return next(c for c in result["courses"] if c["course"]["id"] == cid)["changes"]


# ------------------------------------------------------------------ semantics


def test_assignment_due_date_change_and_unchanged_count() -> None:
    old = snapshot(
        course_entry(
            assignments=[assignment("10", "HW1", "2026-02-01T09:00:00"), assignment("11", "HW2")]
        )
    )
    new = snapshot(
        course_entry(
            assignments=[assignment("10", "HW1", "2026-02-03T09:00:00"), assignment("11", "HW2")]
        )
    )
    result = compare_snapshots(old, new)
    (change,) = changes_of(result)
    assert change["status"] == "changed" and change["key"] == {"id": "10"}
    assert change["fields"] == [
        {"field": "due_date", "old": "2026-02-01T09:00:00", "new": "2026-02-03T09:00:00"}
    ]
    meta = result["courses"][0]["sources"]["assignments"]
    assert meta["comparison"] == "compared" and meta["unchanged_count"] == 1
    assert result["summary"]["changed"] == 1


def test_null_to_value_is_a_change_not_a_zero() -> None:
    old = snapshot(course_entry(grades=[grade_row("Essay")]))
    new = snapshot(course_entry(grades=[grade_row("Essay", "88%")]))
    (change,) = changes_of(compare_snapshots(old, new))
    assert change["status"] == "changed"
    assert change["fields"] == [{"field": "displayed_grade", "old": None, "new": "88%"}]


def test_grade_display_string_change_is_not_an_official_final_grade_claim() -> None:
    result = compare_snapshots(
        snapshot(course_entry(grades=[grade_row("Quiz", "B")])),
        snapshot(course_entry(grades=[grade_row("Quiz", "A")])),
    )
    assert any("official final-grade" in n for n in result["evidence_notes"])
    assert changes_of(result)[0]["fields"][0]["field"] == "displayed_grade"


def test_new_announcement_is_newly_observed_with_coverage_note() -> None:
    result = compare_snapshots(
        snapshot(course_entry(notices=[notice("5", "Old news")])),
        snapshot(course_entry(notices=[notice("5", "Old news"), notice("6", "Fresh")])),
    )
    (change,) = changes_of(result)
    assert change["status"] == "newly_observed" and change["key"] == {"id": "6"}
    assert "pre-existed" in change["note"]  # earlier coverage unproven


def test_announcement_body_change_reports_flag_not_content() -> None:
    result = compare_snapshots(
        snapshot(course_entry(notices=[notice("5", "T", "secret old body")])),
        snapshot(course_entry(notices=[notice("5", "T", "secret new body")])),
    )
    (change,) = changes_of(result)
    assert change["fields"] == [{"field": "body", "changed": True}]
    assert "secret" not in json.dumps(result)
    assert "detail_reference" not in json.dumps(result) and "/d2l/private" not in json.dumps(result)


def test_removed_observation_under_incomplete_coverage_is_not_a_deletion() -> None:
    old = snapshot(course_entry(assignments=[assignment("10", "HW1"), assignment("11", "HW2")]))
    new = snapshot(course_entry(assignments=[assignment("10", "HW1")]))
    (change,) = changes_of(compare_snapshots(old, new))
    assert change["status"] == "unknown_due_to_incomplete_source"
    assert change["reason"] == "coverage_not_proven_complete"
    assert "deleted" not in json.dumps(change)


def test_not_observed_requires_boundary_evidence_on_both_sides() -> None:
    states = {"assignments": src(completeness=BOUNDARY)}
    old = snapshot(course_entry(assignments=[assignment("10", "A")], states=states))
    new = snapshot(course_entry(assignments=[], states=states))
    assert changes_of(compare_snapshots(old, new))[0]["status"] == "not_observed"
    weaker = snapshot(
        course_entry(assignments=[], states={"assignments": src("success", "unknown")})
    )
    assert changes_of(compare_snapshots(old, weaker))[0]["status"] == (
        "unknown_due_to_incomplete_source"
    )
    truncated = snapshot(
        course_entry(
            assignments=[], states={"assignments": src("success", "potentially_truncated")}
        )
    )
    assert changes_of(compare_snapshots(old, truncated))[0]["status"] == (
        "unknown_due_to_incomplete_source"
    )


def test_duplicate_grade_labels_are_ambiguous_and_never_value_compared() -> None:
    old = snapshot(course_entry(grades=[grade_row("Quiz", "A"), grade_row("Quiz", "B")]))
    new = snapshot(course_entry(grades=[grade_row("Quiz", "C"), grade_row("Quiz", "B")]))
    (change,) = changes_of(compare_snapshots(old, new))
    assert change["status"] == "ambiguous" and change["reason"] == "duplicate_identity"
    assert (change["old_count"], change["new_count"]) == (2, 2)
    assert "fields" not in change
    # One side duplicated, other unique: still ambiguous.
    one = snapshot(course_entry(grades=[grade_row("Quiz", "A")]))
    assert changes_of(compare_snapshots(one, new))[0]["status"] == "ambiguous"


def test_duplicate_assignment_ids_are_ambiguous() -> None:
    dup = snapshot(course_entry(assignments=[assignment("10", "A"), assignment("10", "B")]))
    ok = snapshot(course_entry(assignments=[assignment("10", "A")]))
    assert changes_of(compare_snapshots(dup, ok))[0]["status"] == "ambiguous"


def test_duplicate_titles_with_distinct_ids_are_matched_by_id_not_title() -> None:
    old = snapshot(
        course_entry(assignments=[assignment("1", "Essay", "d1"), assignment("2", "Essay", "d2")])
    )
    new = snapshot(
        course_entry(assignments=[assignment("1", "Essay", "d1"), assignment("2", "Essay", "d3")])
    )
    (change,) = changes_of(compare_snapshots(old, new))
    assert change["key"] == {"id": "2"} and change["status"] == "changed"


def test_failed_grades_source_is_unknown_never_empty() -> None:
    failed = {"grades": src("failed")}
    old = snapshot(course_entry(grades=[grade_row("Quiz", "A")]))
    new = snapshot(course_entry(states=failed))
    result = compare_snapshots(old, new)
    meta = result["courses"][0]["sources"]["grades"]
    assert (
        meta["comparison"] == "unknown_due_to_incomplete_source"
        and meta["reason"] == "source_failed"
    )
    assert changes_of(result) == []  # nothing claimed as removed
    assert result["summary"]["unknown_due_to_incomplete_source"] == 1
    # Failed on the older side as well.
    result2 = compare_snapshots(new, old)
    assert result2["courses"][0]["sources"]["grades"]["comparison"] == (
        "unknown_due_to_incomplete_source"
    )


def test_unrequested_source_is_unsupported() -> None:
    skipped = {"announcements": src("not_requested")}
    result = compare_snapshots(
        snapshot(course_entry(states=skipped)), snapshot(course_entry(notices=[notice("1", "x")]))
    )
    assert result["courses"][0]["sources"]["announcements"]["comparison"] == "unsupported"
    assert result["summary"]["unsupported"] == 1


def test_course_missing_from_one_snapshot_is_not_claimed_as_unenrollment() -> None:
    old = snapshot(course_entry("1"), course_entry("2"))
    new = snapshot(course_entry("2"), course_entry("3"))
    result = compare_snapshots(old, new)
    by_id = {c["course"]["id"]: c for c in result["courses"]}
    assert by_id["1"]["presence"] == "only_in_older" and by_id["1"]["status"] == "not_observed"
    assert by_id["3"]["presence"] == "only_in_newer" and by_id["3"]["status"] == "newly_observed"
    assert "not evidence of enrollment change" in by_id["1"]["note"]
    assert by_id["1"]["changes"] == []  # records of an unmatched course are never diffed


def test_comparison_is_deterministic_and_order_independent() -> None:
    a = snapshot(
        course_entry("2", grades=[grade_row("Z", "A", "2"), grade_row("A", "B", "2")]),
        course_entry("1", assignments=[assignment("3", "x"), assignment("1", "y")]),
    )
    b = copy.deepcopy(a)
    b["courses"][0]["grade_items"].reverse()
    b["courses"][1]["assignments"].append(assignment("9", "new"))
    first = compare_snapshots(a, b)
    assert json.dumps(first) == json.dumps(compare_snapshots(a, b))
    assert [c["course"]["id"] for c in first["courses"]] == ["1", "2"]
    assert [x["key"]["id"] for x in changes_of(first, "1")] == ["9"]


def test_values_are_sanitized_and_bounded() -> None:
    old = snapshot(course_entry(assignments=[assignment("1", "A")]))
    nasty = "Name\x1b]0;x\x07\u202e" + "z" * 500
    new = snapshot(course_entry(assignments=[assignment("1", nasty)]))
    out = json.dumps(compare_snapshots(old, new), ensure_ascii=False)
    assert "\x1b" not in out and "\u202e" not in out and "\x07" not in out
    assert "z" * 250 not in out


# ------------------------------------------------------------------- loading


def write(path: Path, document: object) -> Path:
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_loader_accepts_utf8_bom_and_returns_document(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(snapshot(course_entry())).encode())
    assert load_snapshot_document(path)["schema_version"] == 1


@pytest.mark.parametrize("nested", [False, True])
def test_loader_rejects_duplicate_json_keys_without_echo(tmp_path: Path, nested: bool) -> None:
    payload = json.dumps(snapshot(course_entry()))
    if nested:
        payload = payload.replace(
            '"status": "success"', '"status": "failed", "status": "success"', 1
        )
    else:
        payload = payload.replace(
            '"schema_version": 1', '"schema_version": 999, "schema_version": 1', 1
        )
    path = tmp_path / "private-duplicate.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(CompareInputError, match="malformed_json") as caught:
        load_snapshot_document(path)
    assert str(path) not in str(caught.value)
    cli_result = runner.invoke(cli.app, ["snapshot", "inspect", str(path), "--json"])
    assert cli_result.exit_code == 1 and cli_result.stdout == ""
    assert "malformed_json" in cli_result.stderr and str(path) not in cli_result.stderr


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"{not json", "malformed_json"),
        (b"", "malformed_json"),
        (b"[]", "invalid_structure"),
        (b"NaN", "malformed_json"),
        (b'{"schema_version": 1, "x": Infinity}', "malformed_json"),
        (b"\xff\xfe{\x00}\x00", "unsupported_encoding_utf16"),
        (b"\xff\xff\xff", "invalid_encoding"),
        pytest.param(b"[" * 100_000, "malformed_json", id="deeply-nested"),
        (json.dumps({"schema_version": 2}).encode(), "unsupported_schema"),
        (json.dumps({"schema_version": True}).encode(), "unsupported_schema"),
        (json.dumps({"schema_version": "1"}).encode(), "unsupported_schema"),
        (json.dumps({}).encode(), "unsupported_schema"),
        (
            json.dumps({**snapshot(course_entry()), "kind": "grades_overview"}).encode(),
            "invalid_structure",
        ),
    ],
    ids=lambda v: v if isinstance(v, str) else None,
)
def test_loader_rejects_with_fixed_code(tmp_path: Path, payload: bytes, code: str) -> None:
    path = tmp_path / "bad.json"
    path.write_bytes(payload)
    with pytest.raises(CompareInputError) as caught:
        load_snapshot_document(path)
    assert caught.value.code == code
    assert str(path) not in str(caught.value) and "schema" not in repr(caught.value.args[1:])


def test_loader_rejects_structural_lies(tmp_path: Path) -> None:
    good = snapshot(course_entry(assignments=[assignment("1", "A")]))
    variants = []
    bad = copy.deepcopy(good)
    bad["courses"][0]["assignments"][0]["name"] = 5
    variants.append(bad)
    bad = copy.deepcopy(good)
    bad["courses"][0]["assignments"][0]["course_id"] = "999"
    variants.append(bad)
    bad = copy.deepcopy(good)
    bad["courses"][0]["sources"]["grades"]["status"] = "weird"
    variants.append(bad)
    bad = copy.deepcopy(good)
    bad["courses"][0]["course"]["id"] = "abc"
    variants.append(bad)
    bad = copy.deepcopy(good)
    bad["courses"].append(copy.deepcopy(bad["courses"][0]))  # duplicate course id
    variants.append(bad)
    bad = copy.deepcopy(good)
    del bad["courses"][0]["grade_items"]
    variants.append(bad)
    bad = copy.deepcopy(good)
    bad["partial"] = "no"
    variants.append(bad)
    for variant in variants:
        with pytest.raises(CompareInputError) as caught:
            validate_snapshot_document(variant)
        assert caught.value.code == "invalid_structure"


def test_loader_enforces_size_and_record_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path / "s.json", snapshot(course_entry(assignments=[assignment("1", "A")])))
    monkeypatch.setattr(sc, "MAX_INPUT_BYTES", 50)
    with pytest.raises(CompareInputError) as caught:
        load_snapshot_document(path)
    assert caught.value.code == "file_too_large"
    monkeypatch.setattr(sc, "MAX_INPUT_BYTES", 5 * 1024 * 1024)
    monkeypatch.setattr(sc, "MAX_RECORDS", 2)
    many = write(
        tmp_path / "m.json",
        snapshot(course_entry(assignments=[assignment(str(i), "A") for i in range(3)])),
    )
    with pytest.raises(CompareInputError) as caught:
        load_snapshot_document(many)
    assert caught.value.code == "too_many_records"


def test_loader_rejects_missing_directory_and_special_paths(tmp_path: Path) -> None:
    for target, code in (
        (tmp_path / "missing.json", "file_unreadable"),
        (tmp_path, "not_a_regular_file"),
    ):
        with pytest.raises(CompareInputError) as caught:
            load_snapshot_document(target)
        assert caught.value.code == code
    with pytest.raises(CompareInputError):
        load_snapshot_document(Path("bad\x00name.json"))


def test_loader_rejects_symlink_input(tmp_path: Path) -> None:
    real = write(tmp_path / "real.json", snapshot(course_entry()))
    link = tmp_path / "link.json"
    try:
        os.symlink(real, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(CompareInputError) as caught:
        load_snapshot_document(link)
    assert caught.value.code == "not_a_regular_file"


# ----------------------------------------------------------------------- CLI


def test_cli_text_and_json_are_offline_and_deterministic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: object, **__: object) -> None:
        raise AssertionError("compare must not load config, credentials or network")

    for name in ("_load_cli_config", "_build_auth_service", "_build_snapshot_service"):
        monkeypatch.setattr(cli, name, forbidden)
    old = write(
        tmp_path / "old.json", snapshot(course_entry(assignments=[assignment("1", "HW", "x")]))
    )
    new = write(
        tmp_path / "new.json", snapshot(course_entry(assignments=[assignment("1", "HW", "y")]))
    )
    before = sorted(p.name for p in tmp_path.iterdir())
    text = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new)])
    assert text.exit_code == 0 and "[changed] assignments: HW; due_date: x -> y" in text.stdout
    as_json = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--json"])
    assert as_json.exit_code == 0
    payload = json.loads(as_json.stdout)
    assert payload["kind"] == "snapshot_comparison" and payload["schema_version"] == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == before  # no files created
    again = runner.invoke(cli.app, ["snapshot", "compare", str(old), str(new), "--json"])
    assert again.stdout == as_json.stdout


def test_cli_errors_are_fixed_and_do_not_echo_path_or_content(tmp_path: Path) -> None:
    secret_name = "private-\x1b[31mstudent\x1b[0m.json"
    bad = tmp_path / "bad.json"
    bad.write_text('{"secret-student-record": ', encoding="utf-8")
    good = write(tmp_path / "good.json", snapshot(course_entry()))
    for args in (
        [str(bad), str(good)],
        [str(good), str(tmp_path / secret_name.replace("\x1b", ""))],
    ):
        result = runner.invoke(cli.app, ["snapshot", "compare", *args])
        assert result.exit_code == 1 and result.stdout == ""
        assert result.stderr.strip().startswith("error: cannot compare: ")
        assert "secret" not in result.stderr and "private-" not in result.stderr
        assert str(tmp_path) not in result.stderr and "\x1b" not in result.stderr


def test_cli_requires_both_paths_and_leaves_snapshot_default_working() -> None:
    assert runner.invoke(cli.app, ["snapshot", "compare"]).exit_code == 2
    assert runner.invoke(cli.app, ["snapshot", "compare", "only-one.json"]).exit_code == 2
    helped = runner.invoke(cli.app, ["snapshot", "--help"])
    assert helped.exit_code == 0 and "compare" in helped.stdout
