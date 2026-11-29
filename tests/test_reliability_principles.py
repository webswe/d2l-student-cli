"""Cross-cutting reliability principles, asserted end to end on fictional data.

Each test names the principle it protects. They do not replace the per-module
tests; they make the shared guarantees explicit in one place.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import httpx
import pytest
import respx
from test_academic_views_cli import Auth, Courses, Reader, build, course, grade
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.client.errors import (
    AuthExpiredError,
    D2LError,
    NetworkUnavailableError,
    NotAuthenticatedError,
    PermissionDeniedError,
    ProviderEndpointChangedError,
    RateLimitedError,
    UnexpectedProviderError,
)
from d2l_cli.client.http import D2LHttpClient
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.models.assignment_completeness import (
    AssignmentCompleteness,
    AssignmentCompletenessStatus,
    AssignmentListPage,
)

runner = CliRunner()
BASE = "https://example.brightspace.com"


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> tuple[Courses, Reader]:
    service, courses, reader = build([course("1", "ART100"), course("2", "BIO200")])
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return courses, reader


def snapshot_json() -> dict[str, Any]:
    result = runner.invoke(cli.app, ["snapshot", "--json"])
    return json.loads(result.stdout)  # type: ignore[no-any-return]


def all_keys(node: Any) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in all_keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in all_keys(v)}
    return set()


# --------------------------------------------------------------------------- H2


def test_a_failed_source_is_not_an_empty_successful_source(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.grades["1"] = ProviderEndpointChangedError("grades markup changed")
    payload = snapshot_json()
    failed, empty = (
        payload["courses"][0]["sources"]["grades"],
        payload["courses"][1]["sources"]["grades"],
    )
    assert failed["status"] == "failed" and failed["error_code"] == "ProviderEndpointChangedError"
    assert empty["status"] == "success"
    assert failed["observed_row_count"] is None and failed["completeness"] is None
    assert payload["partial"] is True and "grades" not in payload["successful_sources"]


def test_an_incomplete_list_is_not_reported_as_complete(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.assignments["1"] = (Assignment("1", "1", "HW", None, None),)
    original = reader.get_assignment_list

    def truncated(cid: str) -> AssignmentListPage:
        page = original(cid)
        return AssignmentListPage(
            page.assignments,
            AssignmentCompleteness(AssignmentCompletenessStatus.POTENTIALLY_TRUNCATED, 50, 50),
        )

    reader.get_assignment_list = truncated  # type: ignore[method-assign]
    payload = snapshot_json()
    assert (
        payload["courses"][0]["sources"]["assignments"]["completeness"] == "potentially_truncated"
    )
    markdown = runner.invoke(cli.app, ["snapshot", "--format", "markdown"]).stdout
    assert "potentially_truncated" in markdown and "totals are unverified" in markdown


def test_missing_grades_are_null_never_zero(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Pending essay"),)
    item = snapshot_json()["courses"][0]["grade_items"][0]
    assert item["displayed_grade"] is None and item["displayed_points"] is None
    assert item["displayed_weight"] is None
    text = runner.invoke(cli.app, ["grades", "overview"]).stdout
    assert "grade: unknown" in text and "grade: 0" not in text
    md = runner.invoke(cli.app, ["snapshot", "--format", "markdown"]).stdout
    assert "grade: unknown" in md


def test_duplicate_labels_and_rows_are_retained_not_collapsed(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Quiz", "A"), grade("1", "Quiz", "A"), grade("1", "Quiz", "B"))
    for extra in ((), ("--sources", "grades")):
        items = json.loads(runner.invoke(cli.app, ["snapshot", "--json", *extra]).stdout)
        assert len(items["courses"][0]["grade_items"]) == 3
    view = json.loads(runner.invoke(cli.app, ["grades", "overview", "--json"]).stdout)
    assert [i["index"] for i in view["courses"][0]["grade_items"]] == [0, 1, 2]


def test_duplicate_assignment_identity_with_different_content_fails_the_source(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.assignments["1"] = (
        Assignment("7", "1", "Essay", None, None),
        Assignment("7", "1", "Different essay", None, None),
    )
    state = snapshot_json()["courses"][0]["sources"]["assignments"]
    assert state["status"] == "failed" and state["error_code"] == "InvalidNormalizedData"


def test_a_missing_due_date_is_unknown_not_overdue_or_no_deadline(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.assignments["1"] = (
        Assignment("1", "1", "Undated", None, None),
        Assignment("2", "1", "Dated", None, None, datetime(2000, 1, 1)),  # far in the past
    )
    outputs = [
        runner.invoke(cli.app, ["assignments", "dashboard", "--json"]).stdout,
        runner.invoke(cli.app, ["assignments", "dashboard"]).stdout,
        runner.invoke(cli.app, ["assignments", "dashboard", "--format", "markdown"]).stdout,
        runner.invoke(cli.app, ["snapshot", "--format", "markdown"]).stdout,
    ]
    for text in outputs:
        # The explanatory note legitimately says "not that there is no deadline".
        asserted = text.replace("not that there is no deadline", "")
        assert not re.search(r"(?i)\b(overdue|late|past due|missing|no deadline)\b", asserted), text
    payload = json.loads(outputs[0])
    undated = next(i for i in payload["items"] if i["id"] == "1")
    assert undated["due_date"] is None and undated["due_date_recognized"] is False


def test_an_unknown_announcement_date_is_never_fabricated(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.announcements["1"] = (Announcement("1", "5", "Notice", "Body", "/d/5"),)
    payload = snapshot_json()
    # Course start/end dates exist on the course object; announcements carry no date field.
    records = payload["courses"][0]["announcements"]
    assert records and not {
        k for r in records for k in r if "date" in k.lower() or "time" in k.lower()
    }
    overview = json.loads(runner.invoke(cli.app, ["announcements", "overview", "--json"]).stdout)
    assert not {
        k
        for c in overview["courses"]
        for a in c["announcements"]
        for k in a
        if "date" in k.lower() or "time" in k.lower()
    }
    assert overview["chronological_order_verified"] is False


def test_provider_grade_strings_are_never_turned_into_calculated_grades(
    wired: tuple[Courses, Reader],
) -> None:
    _, reader = wired
    reader.grades["1"] = (grade("1", "Lab", "85%", "17 / 20", "10%"),)
    forbidden = re.compile(r"(?i)(final_grade|average|gpa|calculated_(?!false)|weighted_total)")
    for command in (
        ["snapshot", "--json"],
        ["grades", "overview", "--json"],
        ["student", "overview", "--json"],
    ):
        keys = all_keys(json.loads(runner.invoke(cli.app, command).stdout))
        assert not {k for k in keys if forbidden.search(k)} - {"official_final_grade_calculated"}
    view = json.loads(runner.invoke(cli.app, ["grades", "overview", "--json"]).stdout)
    assert view["official_final_grade_calculated"] is False


def test_documentation_does_not_claim_authenticated_gets_are_side_effect_free() -> None:
    from pathlib import Path

    claims = re.compile(
        r"(?i)(gets? (?:is|are) (?:free of|without) (?:any )?side[- ]effects?|"
        r"guarantee[sd]? (?:no|zero) (?:read[- ]state|side))"
    )
    for path in list(Path("docs").glob("*.md")) + [Path("README.md"), Path("SECURITY.md")]:
        assert not claims.search(path.read_text(encoding="utf-8")), path


# --------------------------------------------------------------------------- H3


@respx.mock
@pytest.mark.parametrize(
    ("make_response", "expected"),
    [
        (lambda: httpx.Response(429, headers={"Retry-After": "1"}), RateLimitedError),
        (lambda: httpx.Response(401), NotAuthenticatedError),
        (lambda: httpx.Response(403), PermissionDeniedError),
        (lambda: httpx.Response(500), UnexpectedProviderError),
        (lambda: httpx.Response(503), UnexpectedProviderError),
        (lambda: httpx.ConnectTimeout("t"), NetworkUnavailableError),
        (lambda: httpx.ReadTimeout("t"), NetworkUnavailableError),
        (lambda: httpx.ConnectError("c"), NetworkUnavailableError),
    ],
    ids=["429", "401", "403", "500", "503", "connect-timeout", "read-timeout", "connect-error"],
)
def test_transport_never_retries_automatically(
    make_response: Any, expected: type[D2LError]
) -> None:
    response = make_response()
    route = respx.get(f"{BASE}/d2l/api/probe")
    if isinstance(response, Exception):
        route.mock(side_effect=response)
    else:
        route.mock(return_value=response)
    with D2LHttpClient(BASE) as client, pytest.raises(expected):
        client.get("/d2l/api/probe")
    assert route.call_count == 1  # no hidden retry, backoff or re-auth


def test_client_timeout_is_finite_for_every_phase() -> None:
    client = D2LHttpClient(BASE)
    try:
        timeout = client._client.timeout  # noqa: SLF001 - verifying configuration
        phases = [timeout.connect, timeout.read, timeout.write, timeout.pool]
        assert all(p is not None and 0 < p <= 60 for p in phases)
    finally:
        client.close()


@pytest.mark.parametrize(
    "error",
    [
        RateLimitedError("rate limited", retry_after_seconds=30),
        AuthExpiredError("session expired"),
        NotAuthenticatedError("not signed in"),
        PermissionDeniedError("denied"),
        NetworkUnavailableError("offline"),
        UnexpectedProviderError("server error"),
        ProviderEndpointChangedError("layout changed"),
    ],
    ids=lambda e: type(e).__name__,
)
@pytest.mark.parametrize(
    "command",
    [
        ["snapshot", "--json"],
        ["snapshot", "--format", "markdown"],
        ["grades", "overview", "--json"],
        ["assignments", "dashboard", "--json"],
        ["announcements", "overview", "--json"],
        ["student", "overview", "--json"],
    ],
    ids=lambda c: " ".join(c[:2]),
)
def test_session_and_rate_limit_errors_abort_cleanly_without_records_or_retry(
    wired: tuple[Courses, Reader], command: list[str], error: D2LError
) -> None:
    courses, reader = wired
    reader.assignments["1"] = reader.grades["1"] = reader.announcements["1"] = error
    result = runner.invoke(cli.app, command)
    if isinstance(error, (RateLimitedError, AuthExpiredError, NotAuthenticatedError)):
        # Account-wide conditions abort the run instead of being recorded per course.
        assert result.exit_code == 1 and result.stdout == ""
        assert len(reader.calls) == 1  # stopped at the first failing read, never retried
        assert result.stderr.count("\n") == 1 and result.stderr.startswith("error:")
    else:
        # Per-source failures are recorded, never silently turned into empty lists.
        assert "\x1b" not in result.stdout + result.stderr
        if result.exit_code == 0 and "--json" in command:
            document = json.loads(result.stdout)
            assert document["partial"] is True
    assert courses.calls == 1


def test_unexpected_exceptions_in_a_reader_do_not_print_records(
    wired: tuple[Courses, Reader],
) -> None:
    """A non-D2L failure (programming error) must not leak the student's rows."""
    _, reader = wired
    reader.grades["1"] = (grade("1", "SECRET-GRADE-ROW", "A"),)

    def exploding(_: str) -> object:
        raise RuntimeError("unexpected")

    reader.get_announcement_list = exploding  # type: ignore[method-assign]
    result = runner.invoke(cli.app, ["snapshot", "--json"])
    assert result.exit_code != 0
    assert "SECRET-GRADE-ROW" not in (result.stdout or "") + (result.stderr or "")


def test_json_stdout_stays_pure_when_a_partial_result_warns(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.announcements["2"] = UnexpectedProviderError("server error")
    result = runner.invoke(cli.app, ["snapshot", "--json"])
    assert result.exit_code == 0 and "warning:" in result.stderr
    assert json.loads(result.stdout)["partial"] is True  # the whole of stdout is one JSON object
    assert result.stdout.count("\n") == 1


def test_error_text_is_one_bounded_control_free_line(wired: tuple[Courses, Reader]) -> None:
    _, reader = wired
    reader.assignments["1"] = RateLimitedError("slow down", retry_after_seconds=10**9)
    result = runner.invoke(cli.app, ["snapshot", "--json"])
    assert result.exit_code == 1 and len(result.stderr) < 300
    assert all(ord(c) >= 32 or c == "\n" for c in result.stderr)
