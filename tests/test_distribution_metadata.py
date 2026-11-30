"""Distribution metadata guards: executables, import package and a future rename (offline)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PYPROJECT: dict[str, Any] = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_the_existing_executable_is_kept_and_the_alias_points_at_the_same_entry() -> None:
    scripts = PYPROJECT["project"]["scripts"]
    assert scripts["d2l"] == "d2l_cli:main"
    assert scripts["d2l-student"] == scripts["d2l"]
    assert set(scripts) == {"d2l", "d2l-student"}


def test_the_entry_point_target_exists() -> None:
    import d2l_cli

    assert callable(d2l_cli.main)


def test_the_import_package_is_buildable_under_the_distribution_name() -> None:
    """A rename of ``[project] name`` must not silently change the import package.

    uv_build derives the module from the name unless ``module-name`` says otherwise, so the build
    fails (not the tests) after a rename that forgets it. This test fails first and says why.
    """
    name = PYPROJECT["project"]["name"].replace("-", "_")
    configured = PYPROJECT.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name")
    module = configured or name
    assert (ROOT / "src" / module / "__init__.py").is_file()
    assert (ROOT / "src" / "d2l_cli" / "__init__.py").is_file()


def test_the_credential_namespace_is_independent_of_the_distribution_name() -> None:
    from d2l_cli import credentials

    assert credentials._SERVICE_NAME == "d2l-student-cli"


def test_project_urls_and_license_metadata_are_present() -> None:
    project = PYPROJECT["project"]
    assert project["license"] == "MIT" and project["license-files"] == ["LICENSE"]
    assert project["requires-python"] == ">=3.11"
    for key in ("Homepage", "Repository", "Issues", "Changelog", "Security"):
        assert project["urls"][key].startswith("https://github.com/webswe/d2l-student-cli")


# -- the approved distribution identity (d2l-student-cli) ------------------------------------


def test_the_distribution_is_d2l_student_cli_with_the_unchanged_import_package() -> None:
    assert PYPROJECT["project"]["name"] == "d2l-student-cli"
    assert PYPROJECT["tool"]["uv"]["build-backend"]["module-name"] == "d2l_cli"
    assert (ROOT / "src" / "d2l_cli" / "__init__.py").is_file()
    assert not (ROOT / "src" / "d2l_student_cli").exists()
    assert PYPROJECT["project"]["version"] == "0.1.0"  # the rename is not a release


def test_the_lockfile_names_the_same_distribution() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    ours = [p for p in lock["package"] if p.get("source", {}).get("editable") == "."]
    assert [p["name"] for p in ours] == ["d2l-student-cli"]
    assert not any(p["name"] == "d2l-cli" for p in lock["package"])


def test_the_installed_distribution_and_version_lookup_use_the_new_name() -> None:
    from importlib.metadata import version

    from d2l_cli import app_version

    assert version("d2l-student-cli") == PYPROJECT["project"]["version"]
    assert app_version.installed_version() == version("d2l-student-cli")
    assert app_version.installed_version() != "unknown"
    assert app_version._KNOWN_DISTRIBUTIONS[0] == "d2l-student-cli"


def test_both_executables_are_still_declared() -> None:
    assert PYPROJECT["project"]["scripts"] == {"d2l": "d2l_cli:main", "d2l-student": "d2l_cli:main"}
