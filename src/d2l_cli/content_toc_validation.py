"""Offline harness for the first supervised validation target, ``content_toc`` (not wired).

**Nothing in the CLI calls this module.** It exists so the eventual, separately authorized run is
already written, budget-enforced and tested against fictional mocks. It performs no request on its
own: the caller injects an ``D2LHttpClient``, and a live run additionally needs the owner's written
approval of a concrete tenant and course (docs/CONTENT_TOC_VALIDATION.md).

Guarantees, each covered by tests:

* The client must enforce a request budget of exactly ``MAX_REQUESTS`` (2: one ``versions``
  discovery GET plus one TOC GET). A client without that ceiling is refused before anything is sent.
* The course id is validated before any request.
* The result is a closed ``Observation``. The parsed tree, titles, identifiers and exception text
  are never returned, stored or logged by this module.
* Failures are classified into closed categories; there is no retry, fallback version, second
  course, file route or follow-up of any kind.
"""

from __future__ import annotations

from datetime import date

from d2l_cli.client.errors import (
    AuthExpiredError,
    D2LError,
    MalformedResponseError,
    NetworkUnavailableError,
    NotAuthenticatedError,
    PermissionDeniedError,
    ProviderEndpointChangedError,
    RateLimitedError,
    TLSVerificationError,
)
from d2l_cli.client.http import D2LHttpClient
from d2l_cli.compat_evidence import Observation, make_observation
from d2l_cli.providers.brightspace_content import BrightspaceContentProvider
from d2l_cli.providers.valence_common import is_numeric_id

MAX_REQUESTS = 2  # one versions discovery + one content-tree read
FEATURE = "content_toc"

# error type -> (response_class, http_status_class, error_category)
_FAILURES: tuple[tuple[type[D2LError], tuple[str, str, str]], ...] = (
    (NotAuthenticatedError, ("authentication_required", "unknown", "authentication")),
    (AuthExpiredError, ("authentication_required", "unknown", "authentication")),
    (PermissionDeniedError, ("forbidden", "4xx", "permission")),
    (RateLimitedError, ("rate_limited", "4xx", "rate_limit")),
    (NetworkUnavailableError, ("network_error", "none", "network")),
    (TLSVerificationError, ("network_error", "none", "network")),
    (MalformedResponseError, ("malformed", "unknown", "malformed_response")),
    (ProviderEndpointChangedError, ("malformed", "unknown", "malformed_response")),
)


class HarnessRefusal(Exception):
    """Fixed code; raised before any request when the safety preconditions are not met."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _classify(error: D2LError) -> tuple[str, str, str]:
    for kind, outcome in _FAILURES:
        if isinstance(error, kind):
            return outcome
    return ("unexpected_error", "unknown", "unexpected")


def run_content_toc_validation(
    *,
    client: D2LHttpClient,
    course_id: str,
    tenant_alias: str,
    today: date | None = None,
) -> Observation:
    """Run the single-course content-tree check and return one closed observation."""
    if client.request_budget != MAX_REQUESTS:
        raise HarnessRefusal("request_budget_not_enforced")
    if client.request_count != 0:
        raise HarnessRefusal("client_already_used")
    if not is_numeric_id(course_id):
        raise HarnessRefusal("invalid_course_id")
    when = today or date.today()
    provider = BrightspaceContentProvider(client)
    try:
        tree = provider.list_tree(course_id)
        version = provider.api_version()  # cached by the discovery above; sends nothing
    except D2LError as exc:
        response_class, status_class, category = _classify(exc)
        return make_observation(
            feature=FEATURE,
            tenant_alias=tenant_alias,
            validated_on=when,
            response_class=response_class,
            http_status_class=status_class,
            error_category=category,
            requests_made=client.request_count,
            limitations=("tenant_scoped_evidence", "get_side_effects_unverified"),
            today=when,
        )
    shape = "non_empty" if tree.node_count > 0 else "empty"
    return make_observation(
        feature=FEATURE,
        tenant_alias=tenant_alias,
        validated_on=when,
        response_class="success_json",
        http_status_class="2xx",
        expected_field_observed="yes",
        pagination_evidence="unknown",
        completeness_marker="no",  # the documented TOC carries no completeness marker
        parser_outcome="compatible",
        result_shape=shape,
        advertised_le_version=version if version.count(".") == 1 else None,
        requests_made=client.request_count,
        limitations=("tenant_scoped_evidence", "get_side_effects_unverified"),
        today=when,
    )
