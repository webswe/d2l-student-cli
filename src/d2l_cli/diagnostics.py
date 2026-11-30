"""Local-only diagnostics; never inspects session storage or the provider."""

from __future__ import annotations

import importlib.util
import platform
import sys
from typing import Any

from d2l_cli.app_version import installed_version
from d2l_cli.client.errors import D2LError
from d2l_cli.config import load_config

_DEPENDENCIES = ("certifi", "httpx", "keyring", "playwright", "typer")
_CAPABILITIES = (
    "read_courses",
    "read_assignments",
    "read_displayed_grades",
    "read_announcements",
    "read_academic_overview",
    "get_only_client",
)
_COMMAND_GROUPS = (
    "auth",
    "courses",
    "assignments",
    "grades",
    "announcements",
    "syllabus",
    "calendar",
    "quizzes",
    "discussions",
    "content",
)
_LIMITATIONS = (
    "session_presence_not_checked",
    "provider_compatibility_not_verified",
    "grade_and_announcement_completeness_unknown",
    "assignment_dates_have_no_verified_timezone",
)


def extended_diagnostics_report() -> dict[str, Any]:
    """Schema v2: the v1 fields plus local platform facts. Still offline.

    Nothing here imports playwright, launches a browser, or inspects credential
    storage, sessions, cookies or tokens. ``browser_dependency_present`` reports
    only that the import is resolvable, not that a browser binary is installed.
    """
    from d2l_cli.setup_guide import configuration_source

    report = diagnostics_report()
    report["schema_version"] = 2
    report["platform"] = {"system": platform.system(), "machine": platform.machine()}
    report["configuration_source"] = configuration_source()
    report["python_supported"] = sys.version_info >= (3, 11)
    report["browser_dependency_present"] = report["dependencies"]["playwright"]
    report["command_groups"] = list(_COMMAND_GROUPS)
    return report


def diagnostics_report() -> dict[str, Any]:
    """Return a stable report from package metadata, imports, and non-secret config."""
    app_version = installed_version()

    try:
        load_config()  # Only validates D2L_CLI_BASE_URL; no credential access.
        valid = True
    except D2LError:
        valid = False

    return {
        "schema_version": 1,
        "application_version": app_version,
        "python_version": platform.python_version(),
        "configuration_valid": valid,
        "configuration_error_code": None if valid else "invalid_base_url",
        "dependencies": {
            name: importlib.util.find_spec(name) is not None for name in _DEPENDENCIES
        },
        "local_capabilities": list(_CAPABILITIES),
        "session_presence": "not_checked",
        "provider_verification": "not_performed",
        "known_limitations": list(_LIMITATIONS),
    }


def diagnostics_hints(report: dict[str, Any]) -> list[str]:
    """Plain-language next steps for a diagnostics report. Offline; reads only ``report``.

    Hints are text for people and are never part of the JSON contract. They name only commands
    and environment-variable names, never a path, credential or stored value. The browser hint is
    always included: the ``playwright`` package being importable says nothing about whether the
    Chromium binary it needs has been downloaded.
    """
    hints: list[str] = []
    if not report["configuration_valid"]:
        hints.append(
            "Configuration: D2L_CLI_BASE_URL must be a plain https origin (no credentials, path, "
            "query or fragment). Check one with 'd2l setup --base-url <https-origin>', or remove "
            "the variable to use the built-in default."
        )
    missing = [name for name, present in report["dependencies"].items() if not present]
    if missing:
        hints.append(
            f"Dependencies: {', '.join(missing)} not importable. Reinstall the locked dependencies "
            "('uv sync --locked' in the repository)."
        )
    if report.get("python_supported") is False:
        hints.append("Python: version 3.11 or newer is required.")
    platform_info = report.get("platform")
    if platform_info is not None and platform_info["system"] != "Windows":
        hints.append(
            "Platform: Windows is the only supported system (it needs Windows Credential "
            "Manager); login and stored sessions are not expected to work here."
        )
    hints.append(
        "Browser: the Chromium binary is not checked here. If 'd2l auth login' cannot start a "
        "browser, run 'uv run playwright install chromium' and try again."
    )
    hints.append(
        "Not verified here: whether a session is stored or still valid ('d2l auth status' reports "
        "the stored-session state; a login only succeeds when you complete it), and whether the "
        "site is compatible. Those need a login or provider access, which this command never uses."
    )
    return hints
