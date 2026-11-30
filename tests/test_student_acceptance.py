"""Fictional student workflow, end to end and offline.

Steps that never need Brightspace (setup, diagnostics, saved-snapshot comparison, agent preview) run
with the network disabled. Steps that normally read the provider (snapshot export, content search)
use local test doubles; passing them demonstrates local behavior only and is **not** evidence of
live Brightspace compatibility. No login is simulated.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from test_academic_views_cli import Auth, build, course, grade
from test_content_search import Auth as ContentAuth
from test_content_search import FakeContent
from typer.testing import CliRunner

from d2l_cli import cli

runner = CliRunner()
ROOT = Path(__file__).resolve().parents[1]


def _source() -> dict[str, object]:
    return {
        "status": "success",
        "completeness": "unknown",
        "error_code": None,
        "observed_row_count": None,
        "page_size_ceiling": None,
    }


def _snapshot(due: str, grade_text: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "generated_at": "2026-01-01T00:00:00+00:00",
        "requested_sources": ["assignments", "grades", "announcements"],
        "successful_sources": [],
        "partial": False,
        "service_calls": 4,
        "http_request_count": None,
        "courses": [
            {
                "course": {"id": "1", "code": "FIC100", "name": "Fictional Course"},
                "sources": {n: _source() for n in ("assignments", "grades", "announcements")},
                "assignments": [
                    {
                        "id": "10",
                        "course_id": "1",
                        "name": "Fictional Essay",
                        "submission_status": None,
                        "score": None,
                        "due_date": due,
                    }
                ],
                "grade_items": [
                    {
                        "course_id": "1",
                        "label": "Quiz 1",
                        "displayed_points": None,
                        "displayed_grade": grade_text,
                        "displayed_weight": None,
                        "feedback_availability": "unknown",
                    }
                ],
                "announcements": [],
            }
        ],
    }


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("an offline step attempted network access")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def test_the_complete_fictional_student_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_network: None
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("D2L_CLI_BASE_URL", raising=False)

    # 1. Setup guidance: offline, points at manual login, writes nothing.
    setup = runner.invoke(cli.app, ["setup"])
    assert setup.exit_code == 0 and "auth login" in setup.stdout
    assert list(tmp_path.iterdir()) == []

    # 2. Offline diagnostics: no verdict about the provider or any stored session.
    diagnostics = runner.invoke(cli.app, ["diagnostics", "--json"])
    report = json.loads(diagnostics.stdout)
    assert report["provider_verification"] == "not_performed"
    assert report["session_presence"] == "not_checked"

    # 3. Review saved snapshots and 4. compare two of them locally.
    (tmp_path / "old.json").write_text(
        json.dumps(_snapshot("2026-02-01T09:00:00", "B")), encoding="utf-8"
    )
    (tmp_path / "new.json").write_text(
        json.dumps(_snapshot("2026-02-03T09:00:00", "A")), encoding="utf-8"
    )
    compared = runner.invoke(cli.app, ["snapshot", "compare", "old.json", "new.json", "--json"])
    assert compared.exit_code == 0
    result = json.loads(compared.stdout)
    assert result["summary"]["changed"] == 2
    fields = {f["field"] for c in result["courses"][0]["changes"] for f in c["fields"]}
    assert fields == {"due_date", "displayed_grade"}
    # Displayed values only: the output disclaims final-grade meaning and computes no grade.
    assert "official final-grade change" in compared.stdout
    assert "final_grade" not in compared.stdout and "average" not in compared.stdout.lower()
    text = runner.invoke(cli.app, ["snapshot", "compare", "old.json", "new.json"])
    assert text.exit_code == 0 and "FIC100" in text.stdout

    # Offline comparison created no new file.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["new.json", "old.json"]

    # 7. Agent instructions in preview mode: printed, never written.
    preview = runner.invoke(cli.app, ["agent", "skill", "generate", "--preview"])
    assert preview.exit_code == 0 and len(preview.stdout) > 100
    assert sorted(p.name for p in tmp_path.iterdir()) == ["new.json", "old.json"]


def test_explicit_report_export_with_a_provider_double(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """5. Export is explicit, creates a NEW file, and never overwrites. Provider is a double."""
    service, _, reader = build([course("1", "FIC100")])
    reader.grades["1"] = (grade("1", "Quiz 1", "A"),)
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.chdir(tmp_path)
    first = runner.invoke(cli.app, ["snapshot", "--json", "--output", "snap.json"])
    assert first.exit_code == 0 and first.stdout == ""
    assert "academic records" in first.stderr  # the privacy reminder
    again = runner.invoke(cli.app, ["snapshot", "--json", "--output", "snap.json"])
    assert again.exit_code == 2 and "destination_exists" in again.stderr
    # The exported file feeds straight back into the offline comparison.
    same = runner.invoke(cli.app, ["snapshot", "compare", "snap.json", "snap.json", "--json"])
    assert same.exit_code == 0 and json.loads(same.stdout)["summary"]["changed"] == 0


def test_local_content_search_with_a_content_double(monkeypatch: pytest.MonkeyPatch) -> None:
    """6. Search fictional course content; exactly one content-tree read."""
    fake = FakeContent()
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: ContentAuth())
    monkeypatch.setattr(cli, "_build_content_service", lambda *_: fake)
    result = runner.invoke(cli.app, ["content", "search", "--course", "101", "--query", "reading"])
    assert result.exit_code == 0 and "Reading list.pdf" in result.stdout
    assert "completeness is unknown" in result.stderr
    assert fake.calls == ["101"]


def _installed_script() -> Path | None:
    directory = Path(sys.executable).parent
    for name in ("d2l.exe", "d2l"):
        if (directory / name).is_file():
            return directory / name
    return None


def test_the_installed_console_script_passes_the_acceptance_smoke() -> None:
    """The same checks CI runs against a freshly installed wheel, here against this environment."""
    script = _installed_script()
    if script is None:
        pytest.skip("no d2l console script next to this interpreter")
    done = subprocess.run(  # noqa: S603 - fixed argv; a repository script and a local executable
        [
            sys.executable,
            str(ROOT / "scripts" / "acceptance_smoke.py"),
            "--executable",
            str(script),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stdout
    assert "FAIL" not in done.stdout and "no provider compatibility is implied" in done.stdout
