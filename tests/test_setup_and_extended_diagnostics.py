"""Offline setup guidance and schema-v2 diagnostics. No network, files or credentials."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.diagnostics import diagnostics_report, extended_diagnostics_report
from d2l_cli.setup_guide import check_origin

runner = CliRunner()


@pytest.fixture(autouse=True)
def forbid_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("boundary touched")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(cli, "_build_auth_service", boom)
    monkeypatch.setattr(cli, "_load_cli_config", boom)
    monkeypatch.delenv("D2L_CLI_BASE_URL", raising=False)


def test_setup_without_arguments_explains_precedence() -> None:
    result = runner.invoke(cli.app, ["setup"])
    assert result.exit_code == 0
    assert "environment variable" in result.stdout and "no configuration file" in result.stdout
    assert "Current source: default" in result.stdout


def test_setup_valid_origin_prints_commands_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli.app, ["setup", "--base-url", "https://school.example.edu/"])
    assert result.exit_code == 0
    assert '$env:D2L_CLI_BASE_URL = "https://school.example.edu"' in result.stdout
    assert list(tmp_path.iterdir()) == []  # no files written


@pytest.mark.parametrize(
    "bad",
    [
        "http://school.example.edu",
        "https://user:pw-secret@school.example.edu",
        "https://school.example.edu/path",
        "https://school.example.edu?x=1",
        "https://school.example.edu#frag",
        "https://school.example.edu:99999",
        "ftp://school.example.edu",
        " https://school.example.edu",
        'https://scho"ol.example.edu',
        "https://school.example.edu/\x1b[31m",
        "",
    ],
)
def test_setup_rejects_unsafe_values_without_echo(bad: str) -> None:
    result = runner.invoke(cli.app, ["setup", "--base-url", bad])
    assert result.exit_code == 2
    out = result.stdout + result.stderr
    assert "rejected" in out
    assert "pw-secret" not in out and "school.example.edu" not in out and "\x1b" not in out
    assert "$env:" not in out


def test_setup_reports_environment_source_without_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("D2L_CLI_BASE_URL", "https://other.example.edu")
    out = runner.invoke(cli.app, ["setup"]).stdout
    assert "Current source: environment" in out and "other.example.edu" not in out


def test_check_origin_error_codes_are_fixed() -> None:
    assert check_origin("nope").error_code == "invalid_base_url"
    assert check_origin("https://a.example:8443").origin == "https://a.example:8443"


def test_v1_diagnostics_unchanged_and_v2_is_opt_in() -> None:
    v1 = json.loads(runner.invoke(cli.app, ["diagnostics", "--json"]).stdout)
    assert v1["schema_version"] == 1 and "platform" not in v1
    v2 = json.loads(runner.invoke(cli.app, ["diagnostics", "--json", "--extended"]).stdout)
    assert v2["schema_version"] == 2
    assert {k: v for k, v in v2.items() if k in v1 and k != "schema_version"} == {
        k: v for k, v in v1.items() if k != "schema_version"
    }
    assert v2["session_presence"] == "not_checked"
    assert v2["provider_verification"] == "not_performed"
    assert v2["configuration_source"] == "default" and v2["python_supported"] is True
    assert set(v2["platform"]) == {"system", "machine"}
    assert "auth" in v2["command_groups"]


def test_v2_never_echoes_invalid_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("D2L_CLI_BASE_URL", "https://u:topsecret@bad.example/x")
    result = runner.invoke(cli.app, ["diagnostics", "--json", "--extended"])
    payload = json.loads(result.stdout)
    assert payload["configuration_valid"] is False
    assert payload["configuration_source"] == "environment"
    assert "topsecret" not in result.output and "bad.example" not in result.output


def test_extended_text_mode() -> None:
    out = runner.invoke(cli.app, ["diagnostics", "--extended"]).stdout
    assert "Platform:" in out and "Configuration source: default" in out
    assert diagnostics_report()["schema_version"] == 1
    assert extended_diagnostics_report()["schema_version"] == 2
