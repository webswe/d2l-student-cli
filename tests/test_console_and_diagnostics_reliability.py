"""Output-encoding resilience and actionable offline diagnostics (fictional data, no network)."""

from __future__ import annotations

import io
import json
import sys

import pytest
from typer.testing import CliRunner

from d2l_cli import cli, diagnostics
from d2l_cli.console_safety import harden_output_streams
from d2l_cli.diagnostics import diagnostics_hints, diagnostics_report, extended_diagnostics_report
from d2l_cli.models.course import Course
from tests.test_academic_views_cli import Auth, build, course

runner = CliRunner()


def legacy_stream(encoding: str = "cp437") -> io.TextIOWrapper:
    """A pipe-like stream whose code page cannot encode U+2014 or CJK text."""
    return io.TextIOWrapper(
        io.BytesIO(), encoding=encoding, errors="strict", newline="\n", write_through=True
    )


def raw(stream: io.TextIOWrapper) -> bytes:
    return stream.buffer.getvalue()  # type: ignore[attr-defined, no-any-return]


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> None:
    service, _, _ = build([course("1", "ART100")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)


def run_main(monkeypatch: pytest.MonkeyPatch, *argv: str) -> tuple[int, bytes, bytes]:
    out, err = legacy_stream(), legacy_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "argv", ["d2l", *argv])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    code = caught.value.code
    return (code if isinstance(code, int) else 0), raw(out), raw(err)


def test_the_unfixed_path_really_crashes_on_a_legacy_code_page(
    wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: without hardening, the report heading's em dash is not encodable in cp437."""
    monkeypatch.setattr(sys, "stdout", legacy_stream())
    monkeypatch.setattr(sys, "stderr", legacy_stream())
    monkeypatch.setattr(sys, "argv", ["d2l", "grades", "overview"])
    with pytest.raises(UnicodeEncodeError):
        cli.app()


def test_main_prints_a_report_instead_of_a_traceback_on_a_legacy_code_page(
    wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out, err = run_main(monkeypatch, "grades", "overview")
    assert code == 0 and err.count(b"Traceback") == 0
    text = out.decode("cp437")
    assert "ART100 ? Fictional Course 1" in text  # the unencodable dash became '?'
    assert "Grades overview (displayed values)" in text


def test_main_keeps_json_exactly_ascii_and_lossless_on_a_legacy_code_page(
    wired: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cjk = Course("9", "CS9", "课程 — café", "Fall", True, True, False, None, None)
    monkeypatch.setattr(cli, "_build_course_service", lambda *_: _Listing([cjk]))
    code, out, _ = run_main(monkeypatch, "courses", "list", "--json")
    assert code == 0 and out.isascii()
    assert json.loads(out)["courses"][0]["name"] == "课程 — café"


class _Listing:
    def __init__(self, values: list[Course]) -> None:
        self.values = values

    def list_courses(self) -> list[Course]:
        return self.values


def test_stderr_messages_are_also_protected(monkeypatch: pytest.MonkeyPatch) -> None:
    out, err = legacy_stream(), legacy_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    harden_output_streams()
    print("warning — 课", file=sys.stderr)
    assert raw(err) == b"warning ? ?\n"


def test_hardening_tolerates_streams_that_cannot_be_reconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Plain:  # no reconfigure(), like some wrappers
        def write(self, _: str) -> int:
            return 0

    class Closed:
        def reconfigure(self, **_: object) -> None:
            raise ValueError("I/O operation on closed file")

    monkeypatch.setattr(sys, "stdout", Plain())
    monkeypatch.setattr(sys, "stderr", Closed())
    harden_output_streams()  # must not raise


def test_utf8_streams_are_untouched_in_content(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n", write_through=True)
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="utf-8"))
    harden_output_streams()
    print("café — 课")
    assert raw(stream).decode("utf-8") == "café — 课\n"


# ------------------------------------------------------------------ diagnostics hints


def hints(**changes: object) -> list[str]:
    report = extended_diagnostics_report()
    report.update(changes)
    return diagnostics_hints(report)


def test_a_healthy_report_still_explains_what_was_not_verified() -> None:
    lines = diagnostics_hints(diagnostics_report())
    joined = " ".join(lines)
    assert "Chromium binary is not checked here" in joined
    assert "playwright install chromium" in joined
    assert "Not verified here" in joined and "never uses" in joined
    assert "Configuration:" not in joined and "Dependencies:" not in joined


def test_invalid_configuration_says_how_to_fix_it_without_echoing_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("D2L_CLI_BASE_URL", "http://user:hunter2@evil.example/path")
    report = diagnostics_report()
    assert report["configuration_valid"] is False
    text = " ".join(diagnostics_hints(report))
    assert "plain https origin" in text and "d2l setup --base-url" in text
    assert "hunter2" not in text and "evil.example" not in text


def test_missing_dependencies_are_named_with_a_reinstall_step() -> None:
    deps = {"certifi": True, "httpx": True, "keyring": False, "playwright": False, "typer": True}
    text = " ".join(hints(dependencies=deps))
    assert "keyring, playwright not importable" in text and "uv sync --locked" in text


def test_unsupported_python_and_platform_are_called_out() -> None:
    linux = {"system": "Linux", "machine": "x86_64"}
    text = " ".join(hints(python_supported=False, platform=linux))
    assert "3.11 or newer" in text
    assert "Windows is the only supported system" in text


def test_windows_gets_no_platform_warning() -> None:
    text = " ".join(hints(platform={"system": "Windows", "machine": "AMD64"}))
    assert "Platform:" not in text


def test_hints_never_contain_paths_or_secrets() -> None:
    text = " ".join(
        hints(
            dependencies={"playwright": False},
            platform={"system": "Linux", "machine": "x"},
            python_supported=False,
            configuration_valid=False,
        )
    )
    assert "\\" not in text and ":/" not in text and "Users" not in text
    assert "token" not in text.lower() and "cookie" not in text.lower()


@pytest.mark.parametrize("argv", [["diagnostics"], ["diagnostics", "--extended"]])
def test_text_diagnostics_keep_existing_lines_and_add_next_steps(argv: list[str]) -> None:
    result = runner.invoke(cli.app, argv)
    assert result.exit_code == 0
    assert "Session presence: not checked; provider verification: not performed" in result.stdout
    assert "Configuration valid: true" in result.stdout
    assert "Next steps:" in result.stdout and "Chromium binary" in result.stdout


@pytest.mark.parametrize(
    "argv", [["diagnostics", "--json"], ["diagnostics", "--extended", "--json"]]
)
def test_json_diagnostics_are_unchanged_and_have_no_guidance_text(argv: list[str]) -> None:
    result = runner.invoke(cli.app, argv)
    payload = json.loads(result.stdout)
    assert "hints" not in payload and "next_steps" not in payload
    version = 2 if "--extended" in argv else 1
    assert payload["schema_version"] == version
    assert payload["session_presence"] == "not_checked"
    assert payload["provider_verification"] == "not_performed"


def test_diagnostics_never_touch_credentials_or_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise AssertionError("diagnostics must stay offline")

    monkeypatch.setattr(cli, "_build_auth_service", boom)
    monkeypatch.setattr(cli, "_load_cli_config", boom)
    monkeypatch.setattr(diagnostics.importlib.util, "find_spec", lambda name: object())
    assert runner.invoke(cli.app, ["diagnostics", "--extended"]).exit_code == 0
