"""The acceptance smoke's scrubbed environment: minimal, secret-free and Windows-startable."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "acceptance_smoke", ROOT / "scripts" / "acceptance_smoke.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = load()


def test_the_scrubbed_environment_keeps_systemdrive_for_store_python(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: without SYSTEMDRIVE, Store Python 3.12 makes a literal '%SystemDrive%' folder."""
    monkeypatch.setenv("SYSTEMDRIVE", "C:")
    monkeypatch.setenv("WINDIR", r"C:\Windows")
    env = smoke._env()
    assert {k.upper() for k in env} >= {"SYSTEMDRIVE", "WINDIR"}


def test_the_scrubbed_environment_carries_no_profile_credential_or_project_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "HOME",
        "USERNAME",
        "D2L_CLI_BASE_URL",
        "GITHUB_TOKEN",
        "PYTHONPATH",
        "VIRTUAL_ENV",
    ):
        monkeypatch.setenv(name, "fictional-value")
    env = smoke._env()
    assert not {k.upper() for k in env} & {
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "HOME",
        "USERNAME",
        "D2L_CLI_BASE_URL",
        "GITHUB_TOKEN",
        "PYTHONPATH",
        "VIRTUAL_ENV",
    }
    assert env["PYTHON_KEYRING_BACKEND"] == "keyring.backends.null.Keyring"
    assert "fictional-value" not in env.values()
