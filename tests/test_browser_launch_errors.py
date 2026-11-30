"""A browser that cannot start must give a fixed, actionable error, never a raw traceback.

Playwright's browser binaries are installed separately and are tied to the Playwright version, so a
package update makes "Executable doesn't exist" the normal first-run failure for existing installs.
Fictional local paths below stand in for a real user profile folder.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.browser_auth import BrowserAuth
from d2l_cli.client.errors import BrowserLaunchError, D2LError

runner = CliRunner()
FICTIONAL_PATH = r"C:\Users\fictional-student\AppData\Local\ms-playwright\chromium-9999\chrome.exe"
PLAYWRIGHT_TEXT = (
    f"BrowserType.launch: Executable doesn't exist at {FICTIONAL_PATH}\n"
    "Looks like Playwright was just installed or updated. Please run: playwright install"
)


class _Chromium:
    def __init__(self, error: Exception) -> None:
        self._error = error

    def launch(self, *, headless: bool) -> Any:
        raise self._error


class _Playwright:
    def __init__(self, error: Exception) -> None:
        self.chromium = _Chromium(error)


def failing_factory(error: Exception) -> Any:
    @contextmanager
    def factory() -> Any:
        yield _Playwright(error)

    return factory


def login_with(error: Exception) -> None:
    BrowserAuth(playwright_factory=failing_factory(error)).login("https://school.example.edu")


def test_a_launch_failure_becomes_a_fixed_safe_error() -> None:
    with pytest.raises(BrowserLaunchError) as caught:
        login_with(RuntimeError(PLAYWRIGHT_TEXT))
    message = str(caught.value)
    assert "playwright install chromium" in message
    assert "fictional-student" not in message and "chrome.exe" not in message
    assert "Executable doesn't exist" not in message
    # The original text (which carries a local path) must not be reachable from the traceback.
    assert caught.value.__cause__ is None and caught.value.__suppress_context__ is True
    assert isinstance(caught.value, D2LError)


@pytest.mark.parametrize(
    "error", [RuntimeError("boom"), OSError(PLAYWRIGHT_TEXT), ValueError(), Exception()]
)
def test_any_launch_failure_is_translated(error: Exception) -> None:
    with pytest.raises(BrowserLaunchError):
        login_with(error)


def test_the_cli_reports_the_error_without_a_traceback_or_local_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Service:
        def login(self, base_url: str) -> None:
            login_with(RuntimeError(PLAYWRIGHT_TEXT))

    monkeypatch.setattr(
        cli, "_load_cli_config", lambda: type("C", (), {"base_url": "https://x.test"})()
    )
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Service())
    result = runner.invoke(cli.app, ["auth", "login"])
    output = result.stdout + result.stderr
    assert result.exit_code == 1
    assert output.startswith("error:") or "error:" in output
    assert "playwright install chromium" in output
    for leak in ("Traceback", "fictional-student", "chrome.exe", "AppData", "BrowserType.launch"):
        assert leak not in output, leak
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_an_invalid_base_url_still_fails_before_any_browser_is_started() -> None:
    started: list[int] = []

    @contextmanager
    def factory() -> Any:
        started.append(1)
        yield _Playwright(RuntimeError("must not be reached"))

    with pytest.raises(D2LError):
        BrowserAuth(playwright_factory=factory).login("http://insecure.example.edu")
    assert started == []
