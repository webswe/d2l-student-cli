"""The version lookup must not depend on what the distribution is called (J3 preparation)."""

from __future__ import annotations

import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import app_version
from d2l_cli.cli import app
from d2l_cli.diagnostics import diagnostics_report

# The distribution name is read from pyproject so a rename never needs a test edit.
DIST = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
)["project"]["name"]
OURS = [SimpleNamespace(group="console_scripts", value="d2l_cli:main")]
OTHER_PROJECT = [SimpleNamespace(group="console_scripts", value="d2l.cli:cli")]


def fake_distributions(table: dict[str, tuple[str, list[Any]]]) -> Any:
    def lookup(name: str) -> Any:
        if name not in table:
            raise PackageNotFoundError(name)
        ver, entry_points = table[name]
        return SimpleNamespace(version=ver, entry_points=entry_points)

    return lookup


def test_installed_version_matches_the_real_installed_distribution() -> None:
    assert app_version.installed_version() == version(DIST)
    assert app_version.installed_version() != "unknown"


@pytest.mark.parametrize("name", ["d2l-cli", "d2l-student-cli"])
def test_works_under_either_distribution_name_even_without_a_package_mapping(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(app_version, "packages_distributions", lambda: {})
    monkeypatch.setattr(app_version, "distribution", fake_distributions({name: ("9.8.7", OURS)}))
    assert app_version.installed_version() == "9.8.7"


def test_a_mapped_distribution_name_is_preferred_and_any_name_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_version, "packages_distributions", lambda: {"d2l_cli": ["brand-new"]})
    monkeypatch.setattr(
        app_version, "distribution", fake_distributions({"brand-new": ("2.0", OURS)})
    )
    assert app_version.installed_version() == "2.0"


def test_an_unrelated_project_with_a_similar_name_is_never_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_version, "packages_distributions", lambda: {})
    monkeypatch.setattr(
        app_version, "distribution", fake_distributions({"d2l-cli": ("0.3.0", OTHER_PROJECT)})
    )
    assert app_version.installed_version() == "unknown"


def test_missing_metadata_and_discovery_failures_are_unknown_not_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app_version, "distribution", fake_distributions({}))
    monkeypatch.setattr(app_version, "packages_distributions", lambda: {})
    assert app_version.installed_version() == "unknown"

    def broken() -> dict[str, list[str]]:
        raise OSError("metadata unavailable")

    monkeypatch.setattr(app_version, "packages_distributions", broken)
    assert app_version.installed_version() == "unknown"


def test_version_flag_and_diagnostics_use_the_shared_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rename must not turn the reported version into 'unknown' without any test noticing."""
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0 and result.stdout.strip() == f"d2l-cli {version(DIST)}"
    assert diagnostics_report()["application_version"] == version(DIST)
    monkeypatch.setattr(app_version, "packages_distributions", lambda: {})
    monkeypatch.setattr(
        app_version, "distribution", fake_distributions({"d2l-student-cli": ("4.5.6", OURS)})
    )
    assert "4.5.6" in CliRunner().invoke(app, ["--version"]).stdout
    assert diagnostics_report()["application_version"] == "4.5.6"
