"""Explicit local report export: fictional data, temporary directories only."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from test_academic_views_cli import Auth, Courses, Reader, build, course, grade
from typer.testing import CliRunner

from d2l_cli import cli, report_export
from d2l_cli.report_export import (
    MAX_REPORT_BYTES,
    ExportError,
    encode_report,
    publish_report,
    validate_destination,
)

runner = CliRunner()


def check(name: str, cwd: Path, fmt: str = "markdown") -> Path:
    return validate_destination(Path(name), cwd=cwd, report_format=fmt)


def code_of(name: str, cwd: Path, fmt: str = "markdown") -> str:
    with pytest.raises(ExportError) as caught:
        check(name, cwd, fmt)
    return caught.value.code


def leftovers(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


# ------------------------------------------------------------------- validate


def test_accepts_new_relative_and_absolute_names(tmp_path: Path) -> None:
    assert check("report.md", tmp_path) == tmp_path.resolve() / "report.md"
    assert (
        validate_destination(tmp_path / "r.json", cwd=Path.cwd(), report_format="json")
        == tmp_path.resolve() / "r.json"
    )
    (tmp_path / "sub").mkdir()
    assert check("sub/ünï.md", tmp_path).name == "ünï.md"


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("", "invalid_path"),
        ("../x.md", "path_traversal"),
        ("sub/../x.md", "path_traversal"),
        ("CON.md", "name_not_portable"),
        ("nul.md", "name_not_portable"),
        ("com1.md", "name_not_portable"),
        ("report.md.", "name_not_portable"),
        ("report.md ", "name_not_portable"),
        ("a<b>.md", "name_not_portable"),
        ("a|b.md", "name_not_portable"),
        ("report.exe", "extension_mismatch"),
        ("report.bat", "extension_mismatch"),
        ("report", "extension_mismatch"),
        ("report.json", "extension_mismatch"),  # markdown format
        ("bad\x00.md", "invalid_path"),
        ("bad\x1b[31m.md", "invalid_path"),
        ("bad\u202e.md", "invalid_path"),
        ("missing-dir/report.md", "parent_missing"),
        ("x" * 300 + ".md", "invalid_path"),
        ("report.md:stream", "unsupported_path"),
        ("\\\\server\\share\\r.md", "unsupported_path"),
        ("//server/share/r.md", "unsupported_path"),
    ],
)
def test_rejects_unsafe_destinations_with_fixed_codes(tmp_path: Path, name: str, code: str) -> None:
    assert code_of(name, tmp_path) == code


def test_existing_file_directory_and_error_never_echo_path(tmp_path: Path) -> None:
    (tmp_path / "taken.md").write_text("keep", encoding="utf-8")
    (tmp_path / "dir.md").mkdir()
    for name in ("taken.md", "dir.md"):
        with pytest.raises(ExportError) as caught:
            check(name, tmp_path)
        assert caught.value.code == "destination_exists"
        assert str(tmp_path) not in str(caught.value) and name not in str(caught.value)
    assert (tmp_path / "taken.md").read_text(encoding="utf-8") == "keep"


def test_existing_and_dangling_symlinks_are_refused(tmp_path: Path) -> None:
    real = tmp_path / "real.md"
    real.write_text("keep", encoding="utf-8")
    try:
        os.symlink(real, tmp_path / "link.md")
        os.symlink(tmp_path / "does-not-exist.md", tmp_path / "dangling.md")
        os.symlink(tmp_path, tmp_path / "linkdir", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this host")
    assert code_of("link.md", tmp_path) == "destination_exists"
    assert code_of("dangling.md", tmp_path) == "destination_exists"
    assert code_of("linkdir/new.md", tmp_path) == "parent_is_link"
    assert not (tmp_path / "does-not-exist.md").exists()  # never written through


@pytest.mark.skipif(os.name != "nt", reason="directory junctions are a Windows feature")
def test_directory_junction_parent_is_refused(tmp_path: Path) -> None:
    import subprocess

    real = tmp_path / "real"
    real.mkdir()
    junction = tmp_path / "junction"
    made = subprocess.run(  # noqa: S603
        ["cmd", "/c", "mklink", "/J", str(junction), str(real)],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("junction creation unavailable")
    assert code_of("junction/new.md", tmp_path) == "parent_is_link"
    assert list(real.iterdir()) == []


# -------------------------------------------------------------------- publish


def test_publish_writes_exact_utf8_bytes_and_leaves_no_temp(tmp_path: Path) -> None:
    target = check("r.md", tmp_path)
    data = encode_report("# Résumé — ünïcode ✓\n")
    publish_report(target, data)
    assert target.read_bytes() == data
    assert target.read_text(encoding="utf-8") == "# Résumé — ünïcode ✓\n"
    assert leftovers(tmp_path) == ["r.md"]
    if os.name == "posix":
        assert (target.stat().st_mode & 0o777) == 0o600


def test_file_introduced_after_validation_is_not_overwritten(tmp_path: Path) -> None:
    target = check("r.md", tmp_path)
    target.write_text("someone else's file", encoding="utf-8")
    with pytest.raises(ExportError) as caught:
        publish_report(target, b"report")
    assert caught.value.code == "destination_exists"
    assert target.read_text(encoding="utf-8") == "someone else's file"
    assert leftovers(tmp_path) == ["r.md"]


def test_symlink_introduced_after_validation_is_not_followed(tmp_path: Path) -> None:
    target = check("r.md", tmp_path)
    victim = tmp_path / "victim.txt"
    try:
        os.symlink(victim, target)  # dangling link appears after the check
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this host")
    with pytest.raises(ExportError):
        publish_report(target, b"report")
    assert not victim.exists()
    assert not any(n.startswith(".d2l-report-") for n in leftovers(tmp_path))


def test_write_failure_cleans_up_and_creates_no_final_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = check("r.md", tmp_path)

    def failing_fsync(_: int) -> None:
        raise OSError("disk full: secret-detail")

    monkeypatch.setattr(report_export.os, "fsync", failing_fsync)
    with pytest.raises(ExportError) as caught:
        publish_report(target, b"report")
    assert caught.value.code == "write_failed" and "secret" not in str(caught.value)
    assert leftovers(tmp_path) == []


def test_link_failure_cleans_up_and_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = check("r.md", tmp_path)

    def failing_link(*_: object) -> None:
        raise OSError("hard links unsupported")

    monkeypatch.setattr(report_export.os, "link", failing_link)
    with pytest.raises(ExportError) as caught:
        publish_report(target, b"report")
    assert caught.value.code == "publish_failed"
    assert leftovers(tmp_path) == []


def test_unwritable_directory_is_a_fixed_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*_: object, **__: object) -> tuple[int, str]:
        raise PermissionError("denied")

    monkeypatch.setattr(report_export.tempfile, "mkstemp", denied)
    with pytest.raises(ExportError) as caught:
        publish_report(tmp_path / "r.md", b"x")
    assert caught.value.code == "directory_not_writable"


def test_oversized_report_is_rejected_before_any_write(tmp_path: Path) -> None:
    with pytest.raises(ExportError) as caught:
        encode_report("x" * (MAX_REPORT_BYTES + 1))
    assert caught.value.code == "report_too_large"
    with pytest.raises(ExportError):
        publish_report(tmp_path / "r.md", b"x" * (MAX_REPORT_BYTES + 1))
    assert leftovers(tmp_path) == []
    assert len(encode_report("x" * MAX_REPORT_BYTES)) == MAX_REPORT_BYTES


# ------------------------------------------------------------------------ CLI


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Courses, Reader, Path]:
    service, courses, reader = build([course("1", "ART100")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.chdir(tmp_path)
    return courses, reader, tmp_path


def test_snapshot_json_output_is_exclusive_with_empty_stdout_and_warning(
    wired: tuple[Courses, Reader, Path],
) -> None:
    _, reader, root = wired
    reader.grades["1"] = (grade("1", "Quiz — ü", "A"),)
    first = runner.invoke(cli.app, ["snapshot", "--json", "--output", "snap.json"])
    assert first.exit_code == 0 and first.stdout == ""  # stdout stays empty/pure
    assert "Wrote " in first.stderr and "academic records" in first.stderr
    document = json.loads((root / "snap.json").read_text(encoding="utf-8"))
    assert (
        document["schema_version"] == 1
        and document["courses"][0]["grade_items"][0]["label"] == "Quiz — ü"
    )
    second = runner.invoke(cli.app, ["snapshot", "--json", "--output", "snap.json"])
    assert second.exit_code == 2 and "destination_exists" in second.stderr
    assert json.loads((root / "snap.json").read_text(encoding="utf-8")) == document


def test_markdown_and_text_exports_and_view_exports(wired: tuple[Courses, Reader, Path]) -> None:
    _, reader, root = wired
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    for args, name in (
        (["snapshot", "--format", "markdown"], "s.md"),
        (["snapshot"], "s.txt"),
        (["grades", "overview", "--format", "markdown", "--search", "quiz"], "g.md"),
        (["student", "overview", "--json"], "student.json"),
        (["assignments", "dashboard"], "a.txt"),
        (["announcements", "overview", "--format", "markdown"], "n.md"),
    ):
        result = runner.invoke(cli.app, [*args, "--output", name])
        assert result.exit_code == 0 and result.stdout == "", (args, result.stderr)
        assert (root / name).stat().st_size > 0
    assert "Academic snapshot" in (root / "s.md").read_text(encoding="utf-8")
    assert "Local filters applied" in (root / "g.md").read_text(encoding="utf-8")


def test_bad_destination_fails_before_credentials_or_provider(
    wired: tuple[Courses, Reader, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    courses, reader, root = wired

    def forbidden(*_: object) -> None:
        raise AssertionError("must not reach credentials")

    monkeypatch.setattr(cli, "_build_auth_service", forbidden)
    for name in ("../x.md", "con.md", "r.exe", "nodir/r.md"):
        result = runner.invoke(cli.app, ["snapshot", "--format", "markdown", "--output", name])
        assert (
            result.exit_code == 2 and result.stdout == "" and "--output rejected" in result.stderr
        )
    mismatch = runner.invoke(cli.app, ["snapshot", "--json", "--output", "r.md"])
    assert mismatch.exit_code == 2
    assert courses.calls == 0 and reader.calls == [] and leftovers(root) == []


def test_total_failure_writes_no_report(wired: tuple[Courses, Reader, Path]) -> None:
    _, reader, root = wired
    reader.grades["1"] = ValueError("boom")
    result = runner.invoke(cli.app, ["grades", "overview", "--json", "--output", "g.json"])
    assert result.exit_code == 1 and "no report written" in result.stderr
    assert leftovers(root) == []


def test_partial_report_is_written_with_failed_statuses(
    wired: tuple[Courses, Reader, Path],
) -> None:
    _, reader, root = wired
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    reader.announcements["1"] = ValueError("x")
    result = runner.invoke(cli.app, ["snapshot", "--json", "--output", "p.json"])
    assert result.exit_code == 0 and "failed sources" in result.stderr
    document = json.loads((root / "p.json").read_text(encoding="utf-8"))
    assert document["partial"] is True
    assert document["courses"][0]["sources"]["announcements"]["status"] == "failed"


def test_cli_write_failure_reports_fixed_code_and_leaves_nothing(
    wired: tuple[Courses, Reader, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, root = wired

    def failing_fsync(_: int) -> None:
        raise OSError("super secret OS message")

    monkeypatch.setattr(report_export.os, "fsync", failing_fsync)
    result = runner.invoke(cli.app, ["snapshot", "--json", "--output", "s.json"])
    assert result.exit_code == 1 and "write_failed" in result.stderr
    assert "secret" not in result.stderr and leftovers(root) == []


def test_help_documents_no_overwrite() -> None:
    out = runner.invoke(cli.app, ["snapshot", "--help"]).stdout
    assert "--output" in out and "NEW" in out


def test_compare_round_trip_through_exported_files(wired: tuple[Courses, Reader, Path]) -> None:
    _, reader, root = wired
    reader.grades["1"] = (grade("1", "Quiz", "B"),)
    assert runner.invoke(cli.app, ["snapshot", "--json", "--output", "old.json"]).exit_code == 0
    reader.grades["1"] = (grade("1", "Quiz", "A"),)
    assert runner.invoke(cli.app, ["snapshot", "--json", "--output", "new.json"]).exit_code == 0
    result = runner.invoke(cli.app, ["snapshot", "compare", "old.json", "new.json", "--json"])
    assert result.exit_code == 0
    change = json.loads(result.stdout)["courses"][0]["changes"][0]
    assert change["status"] == "changed" and change["fields"][0]["new"] == "A"
