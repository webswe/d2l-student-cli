"""Offline first-run guidance. Never writes files, prompts for secrets, or uses the network.

``d2l setup`` only validates a candidate Brightspace origin with the same rules the
HTTP client enforces and prints instructions for setting ``D2L_CLI_BASE_URL``. The
URL is not a secret, but a rejected value is never echoed back.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from d2l_cli.client.errors import D2LError
from d2l_cli.client.http import canonical_origin
from d2l_cli.config import DEFAULT_BASE_URL

ENV_VAR = "D2L_CLI_BASE_URL"
# Defence in depth: only characters that are inert inside a quoted shell string.
_SAFE_ORIGIN = re.compile(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?")


@dataclass(frozen=True, slots=True)
class OriginCheck:
    valid: bool
    origin: str | None  # canonical origin, only when valid
    error_code: str | None  # stable code; never the rejected input


def check_origin(candidate: str) -> OriginCheck:
    try:
        origin = canonical_origin(candidate)
    except D2LError:
        return OriginCheck(False, None, "invalid_base_url")
    if not _SAFE_ORIGIN.fullmatch(origin):
        return OriginCheck(False, None, "unsupported_origin_characters")
    return OriginCheck(True, origin, None)


def configuration_source() -> str:
    """``environment`` when the override variable is set (even if invalid), else ``default``."""
    return "environment" if ENV_VAR in os.environ else "default"


def setup_text(candidate: str | None) -> tuple[str, bool]:
    """Return (guidance text, ok). ``ok`` is False when ``candidate`` was rejected."""
    lines = [
        "D2L-CLI setup (offline: no network access, no files written, no credentials requested)",
        "",
        "Configuration precedence: the D2L_CLI_BASE_URL environment variable, if set;",
        f"otherwise the built-in default ({DEFAULT_BASE_URL}). There is no configuration file.",
        f"Current source: {configuration_source()}",
        "",
    ]
    ok = True
    if candidate is None:
        lines.append(
            "To use a different Brightspace site, run: d2l setup --base-url <https-origin>"
        )
    else:
        result = check_origin(candidate)
        if not result.valid or result.origin is None:
            ok = False
            lines.append(
                "The supplied base URL was rejected (it must be a plain https origin: no "
                "credentials, path, query, fragment or invalid port). It is not echoed."
            )
        else:
            origin = result.origin
            lines += [
                f"Validated origin: {origin}",
                "",
                "Set it for the current PowerShell session only:",
                f'  $env:{ENV_VAR} = "{origin}"',
                "",
                "Or persist it for your Windows user account (new terminals only):",
                f'  [Environment]::SetEnvironmentVariable("{ENV_VAR}", "{origin}", "User")',
                "",
                f"Or in cmd.exe for the current window: set {ENV_VAR}={origin}",
            ]
    lines += [
        "",
        "Next steps:",
        "  1. d2l diagnostics        - check Python, dependencies and configuration (offline)",
        "  2. d2l auth login         - sign in yourself in the browser window (SSO/MFA are manual)",
        "  3. d2l courses list       - first read-only request",
        "",
        "Passwords, tokens and cookies are never accepted by this command.",
        "This command does not verify that the site is a working Brightspace deployment.",
    ]
    return "\n".join(lines) + "\n", ok
