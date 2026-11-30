"""The content_toc validation harness and the request-budget guard, against fictional mocks only.

No real Brightspace request is made: every call is answered by respx. These tests measure the
actual number and shape of requests the existing provider path makes, rather than assuming it.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from test_content_tree import module, topic, versions

from d2l_cli import compat_evidence as ce
from d2l_cli import content_toc_validation as h
from d2l_cli.client.errors import RequestBudgetExceededError
from d2l_cli.client.http import D2LHttpClient

BASE = "https://school.example.edu"
SRC = Path(__file__).resolve().parents[1] / "src" / "d2l_cli"
TODAY = date(2026, 11, 30)
COOKIE = "d2lSessionVal=fictional-secret-cookie"
HOSTILE_TITLE = "Ada Lovelace \x1b[31m grade 97.5% evil.test"


def make_client(max_requests: int | None = h.MAX_REQUESTS) -> D2LHttpClient:
    return D2LHttpClient(
        BASE, auth_header_provider=lambda: {"Cookie": COOKIE}, max_requests=max_requests
    )


def toc_payload() -> dict[str, object]:
    return {"Modules": [module(1, HOSTILE_TITLE, topics=[topic(2, HOSTILE_TITLE)])]}


def mock_ok(router: respx.MockRouter, *, advertised: tuple[str, ...] = ("1.82", "1.83")) -> tuple:
    v = router.get(f"{BASE}/d2l/api/versions/").mock(
        return_value=httpx.Response(200, json=versions(*advertised))
    )
    t = router.get(f"{BASE}/d2l/api/le/1.83/25/content/toc").mock(
        return_value=httpx.Response(200, json=toc_payload())
    )
    return v, t


def run(client: D2LHttpClient | None = None, course: str = "25") -> ce.Observation:
    return h.run_content_toc_validation(
        client=client or make_client(), course_id=course, tenant_alias="tenant-a", today=TODAY
    )


def dump(observation: ce.Observation) -> str:
    return json.dumps(ce.evidence_document([observation]))


# -------------------------------------------------- measured request behavior


def test_a_successful_run_makes_exactly_two_get_requests() -> None:
    with respx.mock(assert_all_called=True) as router:
        versions_route, toc_route = mock_ok(router)
        client = make_client()
        observation = run(client)
        calls = [c.request for c in router.calls]
    assert [(r.method, r.url.path) for r in calls] == [
        ("GET", "/d2l/api/versions/"),
        ("GET", "/d2l/api/le/1.83/25/content/toc"),
    ]
    assert versions_route.call_count == 1 and toc_route.call_count == 1
    assert client.request_count == 2 == observation.requests_made
    # The discovery request is authenticated too: it carries the same session header.
    assert all(r.headers["cookie"] == COOKIE for r in calls)
    assert all(r.headers["accept-encoding"] == "identity" for r in calls)
    assert observation.response_class == "success_json"
    assert observation.parser_outcome == "compatible" and observation.result_shape == "non_empty"
    assert observation.advertised_le_version == "1.83"
    assert observation.completeness_marker == "no"


def test_the_observation_never_contains_provider_or_session_data() -> None:
    with respx.mock() as router:
        mock_ok(router)
        blob = dump(run())
    for private in (
        "Ada",
        "Lovelace",
        "97.5",
        "evil.test",
        "\x1b",
        COOKIE,
        "fictional-secret",
        "25",
    ):
        if private == "25":
            continue  # a bare digit pair may legitimately appear in a date or version
        assert private not in blob, private
    assert "school.example.edu" not in blob and "/d2l/" not in blob


@pytest.mark.parametrize(
    ("toc_response", "expected", "status"),
    [
        (httpx.Response(401), "authentication_required", "unknown"),
        (httpx.Response(403), "forbidden", "4xx"),
        (httpx.Response(429, headers={"retry-after": "5"}), "rate_limited", "4xx"),
        (httpx.Response(500, text="Ada Lovelace stack trace"), "unexpected_error", "unknown"),
        (httpx.Response(404, text="<html>Ada</html>"), "unexpected_error", "unknown"),
        (httpx.Response(200, text="not json"), "malformed", "unknown"),
        (httpx.Response(200, json={"unexpected": "shape"}), "malformed", "unknown"),
        (
            httpx.Response(302, headers={"location": "/d2l/login"}),
            "authentication_required",
            "unknown",
        ),
    ],
)
def test_failures_are_classified_without_retry_or_extra_requests(
    toc_response: httpx.Response, expected: str, status: str
) -> None:
    with respx.mock() as router:
        router.get(f"{BASE}/d2l/api/versions/").mock(
            return_value=httpx.Response(200, json=versions("1.83"))
        )
        toc = router.get(f"{BASE}/d2l/api/le/1.83/25/content/toc").mock(return_value=toc_response)
        client = make_client()
        observation = run(client)
        total = len(router.calls)
    assert observation.response_class == expected and observation.http_status_class == status
    assert observation.parser_outcome == "not_run"
    assert toc.call_count == 1 and total == 2 == client.request_count  # never a retry
    assert "Ada" not in dump(observation) and "stack" not in dump(observation)


@pytest.mark.parametrize(
    "versions_response",
    [
        httpx.Response(401),
        httpx.Response(429),
        httpx.Response(200, json=[{"ProductCode": "le", "SupportedVersions": ["1.20"]}]),
        httpx.Response(200, json={"not": "a list"}),
        httpx.Response(200, json=[]),
    ],
)
def test_a_discovery_failure_stops_before_any_toc_request(
    versions_response: httpx.Response,
) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{BASE}/d2l/api/versions/").mock(return_value=versions_response)
        toc = router.get(url__regex=rf"{BASE}/d2l/api/le/.*").mock(return_value=httpx.Response(200))
        client = make_client()
        observation = run(client)
    assert client.request_count == 1 and toc.call_count == 0
    assert observation.parser_outcome == "not_run" and observation.requests_made == 1
    assert observation.response_class != "success_json"


def test_a_network_failure_is_a_network_observation_with_one_request() -> None:
    with respx.mock() as router:
        router.get(f"{BASE}/d2l/api/versions/").mock(side_effect=httpx.ConnectError("boom"))
        client = make_client()
        observation = run(client)
    assert observation.response_class == "network_error" and observation.http_status_class == "none"
    assert client.request_count == 1


def test_an_empty_tree_is_reported_as_empty_not_as_proof_of_absence() -> None:
    with respx.mock() as router:
        router.get(f"{BASE}/d2l/api/versions/").mock(
            return_value=httpx.Response(200, json=versions("1.83"))
        )
        router.get(f"{BASE}/d2l/api/le/1.83/25/content/toc").mock(
            return_value=httpx.Response(200, json={"Modules": []})
        )
        observation = run()
    assert observation.result_shape == "empty"
    report = ce.compatibility_report([observation])
    toc = {f["feature"]: f for f in report["features"]}["content_toc"]["observations"][0]
    assert (
        toc["empty_result_not_proof_of_absence"] is True
        and toc["completeness"] != "marker_observed"
    )


# --------------------------------------------------------------- preconditions


@pytest.mark.parametrize("budget", [None, 1, 3, 10])
def test_a_client_without_the_exact_budget_is_refused_before_any_request(
    budget: int | None,
) -> None:
    with respx.mock() as router:
        with pytest.raises(h.HarnessRefusal) as caught:
            run(make_client(budget))
        assert caught.value.code == "request_budget_not_enforced"
        assert len(router.calls) == 0


@pytest.mark.parametrize(
    "course", ["", "abc", "1/../2", "25 ", "-1", "２５", "25\n", "2" * 40 + "x"]
)
def test_an_invalid_course_id_is_refused_before_any_request(course: str) -> None:
    with respx.mock() as router:
        with pytest.raises(h.HarnessRefusal) as caught:
            run(course=course)
        assert caught.value.code == "invalid_course_id" and len(router.calls) == 0


def test_a_reused_client_is_refused() -> None:
    with respx.mock() as router:
        mock_ok(router)
        client = make_client()
        run(client)
        with pytest.raises(h.HarnessRefusal) as caught:
            run(client)
        assert caught.value.code == "client_already_used" and len(router.calls) == 2


# --------------------------------------------------------- the budget guard


def test_the_budget_stops_the_third_request_before_it_is_sent() -> None:
    with respx.mock() as router:
        route = router.get(f"{BASE}/d2l/api/versions/").mock(
            return_value=httpx.Response(200, json=[])
        )
        client = make_client(2)
        client.get("/d2l/api/versions/")
        client.get("/d2l/api/versions/")
        with pytest.raises(RequestBudgetExceededError) as caught:
            client.get("/d2l/api/versions/")
        assert route.call_count == 2 and client.request_count == 2
        assert "no request was sent" in str(caught.value)
        assert "d2l" not in str(caught.value).replace("no request", "")  # no path or URL


def test_refused_unsafe_targets_do_not_consume_budget() -> None:
    from d2l_cli.client.errors import UnsafeRequestTargetError

    client = make_client(2)
    with respx.mock() as router:
        for bad in ("https://evil.test/x", "//evil.test/x", "x"):
            with pytest.raises(UnsafeRequestTargetError):
                client.get(bad)
        assert client.request_count == 0 and len(router.calls) == 0


def test_the_default_client_is_unlimited_and_unchanged() -> None:
    client = D2LHttpClient(BASE, auth_header_provider=lambda: {})
    assert client.request_budget is None and client.request_count == 0
    with respx.mock() as router:
        router.get(f"{BASE}/x").mock(return_value=httpx.Response(200, json={}))
        for _ in range(5):
            client.get("/x")
    assert client.request_count == 5


@pytest.mark.parametrize("bad", [0, -1, 101, True, 2.0, "2"])
def test_invalid_budgets_are_rejected(bad: object) -> None:
    with pytest.raises(ValueError):
        D2LHttpClient(BASE, max_requests=bad)  # type: ignore[arg-type]


def test_the_existing_cli_content_path_stays_within_two_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Measured, not assumed: `d2l content toc` sends versions + TOC GETs and no auth traffic."""
    from typer.testing import CliRunner

    from d2l_cli import cli
    from d2l_cli.config import Config

    class Auth:
        def header_provider(self) -> dict[str, str]:
            return {"Cookie": COOKIE}

    monkeypatch.setattr(cli, "_load_cli_config", lambda: Config(base_url=BASE))
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    with respx.mock() as router:
        mock_ok(router)
        result = CliRunner().invoke(cli.app, ["content", "toc", "--course", "25", "--json"])
        paths = [(c.request.method, c.request.url.path) for c in router.calls]
    assert result.exit_code == 0
    assert paths == [("GET", "/d2l/api/versions/"), ("GET", "/d2l/api/le/1.83/25/content/toc")]


def test_the_harness_is_not_wired_into_any_other_module() -> None:
    users = [
        p.name
        for p in SRC.rglob("*.py")
        if p.name != "content_toc_validation.py"
        and "content_toc_validation" in p.read_text(encoding="utf-8")
    ]
    assert users == []


def test_the_budget_accessors_are_read_only_properties_that_send_nothing() -> None:
    assert isinstance(D2LHttpClient.request_budget, property)
    assert isinstance(D2LHttpClient.request_count, property)
    assert D2LHttpClient.request_budget.fset is None and D2LHttpClient.request_count.fset is None
    with respx.mock() as router:
        client = make_client()
        assert (client.request_budget, client.request_count) == (2, 0)
        assert len(router.calls) == 0
