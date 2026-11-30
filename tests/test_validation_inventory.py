"""Validation inventory, manifest and preflight: fictional, offline, fail-closed."""

from __future__ import annotations

import copy
import json
import os
import re
import socket
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli import validation_inventory as vi

runner = CliRunner()


def manifest() -> dict[str, Any]:
    return vi.build_manifest()


def write(tmp_path: Path, document: object, name: str = "m.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_inventory_covers_every_feature_once_with_relative_routes_only() -> None:
    assert [e.feature for e in vi.INVENTORY] == list(vi.FEATURES)
    for entry in vi.INVENTORY:
        for route in (*entry.routes, *entry.excluded_routes):
            assert not re.search(r"https?:|//|@|\d{4,}", route), route
        assert entry.evidence_class in vi.EVIDENCE_CLASSES
        assert 0 <= entry.provider_reads <= vi.MAX_PROVIDER_READS
        assert set(entry.authorizations) <= set(vi.AUTHORIZATIONS)
        assert set(entry.completeness_questions) <= set(vi.COMPLETENESS_QUESTIONS)


def test_historical_single_tenant_use_is_preserved_and_offline_routes_are_not_elevated() -> None:
    by = {e.feature: e for e in vi.INVENTORY}
    for name in ("course_enumeration", "assignment_listing", "displayed_grades", "announcements"):
        assert by[name].evidence_class == "provider_observed_single_tenant"
        assert by[name].historically_observed
    for name in ("content_toc", "syllabus_discovery", "calendar", "quizzes", "discussions"):
        assert by[name].evidence_class == "offline_verified"
        assert not by[name].historically_observed


def test_discussions_are_excluded_from_the_ordinary_batch_and_posts_are_never_a_route() -> None:
    entry = {e.feature: e for e in vi.INVENTORY}["discussions"]
    assert not entry.ordinary_batch_eligible
    assert entry.side_effect_risk == "documented_read_state_risk"
    assert "read_state_risk_acceptance" in entry.authorizations
    assert not any("posts" in route for route in entry.routes)
    report = vi.preflight_report()
    assert "discussions" in report["excluded_from_ordinary_batch"]
    assert "discussions" not in report["ordinary_batch_eligible"]


def test_default_budget_is_one_deliberate_provider_read_per_target() -> None:
    for entry in vi.INVENTORY:
        assert entry.provider_reads <= 1
        assert entry.version_discovery_requests <= 1


def test_the_default_manifest_round_trips_and_is_valid() -> None:
    document = manifest()
    assert vi.validate_manifest(copy.deepcopy(document)) == document


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda d: d.update(schema_version=2), "unsupported_schema_version"),
        (lambda d: d.update(schema_version=True), "unsupported_schema_version"),
        (lambda d: d.update(schema_version="1"), "unsupported_schema_version"),
        (lambda d: d.pop("schema_version"), "unsupported_schema_version"),
        (lambda d: d.update(extra=1), "invalid_manifest"),
        (lambda d: d.update(targets=[]), "invalid_manifest"),
        (lambda d: d.update(targets="x"), "invalid_manifest"),
        (lambda d: d["targets"][0].update(feature="admin_panel"), "unknown_feature"),
        (lambda d: d["targets"][1].update(feature=d["targets"][0]["feature"]), "duplicate_feature"),
        (lambda d: d["targets"][0].update(note="free text"), "invalid_manifest"),
        (lambda d: d["targets"][0].pop("limitations"), "invalid_manifest"),
        (lambda d: d["targets"][0].update(validation_status="approved"), "invalid_manifest"),
        (lambda d: d["targets"][0].update(evidence_class="provider_verified"), "invalid_manifest"),
        (
            lambda d: d["targets"][6].update(evidence_class="provider_observed_single_tenant"),
            "evidence_class_elevated",
        ),
        (
            lambda d: d["targets"][10].update(side_effect_risk="none_known"),
            "side_effect_risk_understated",
        ),
        (
            lambda d: d["targets"][0]["request_budget"].update(provider_reads=2),
            "request_budget_exceeds_inventory",
        ),
        (
            lambda d: d["targets"][0]["request_budget"].update(provider_reads=True),
            "invalid_manifest",
        ),
        (lambda d: d["targets"][0]["request_budget"].update(provider_reads=-1), "invalid_manifest"),
        (lambda d: d["targets"][0]["request_budget"].update(retries=1), "invalid_manifest"),
        (lambda d: d["targets"][0].update(limitations=["a student name"]), "invalid_manifest"),
        (lambda d: d["targets"][0].update(completeness_questions=["x"] * 3), "invalid_manifest"),
        (lambda d: d["targets"][0].update(redaction_requirements={"a": 1}), "invalid_manifest"),
    ],
)
def test_malformed_or_unknown_manifests_fail_closed(mutate: Any, code: str) -> None:
    document = manifest()
    mutate(document)
    with pytest.raises(vi.ManifestError) as caught:
        vi.validate_manifest(document)
    assert caught.value.code == code


def test_non_object_manifests_are_rejected() -> None:
    for bad in (None, [], "x", 3):
        with pytest.raises(vi.ManifestError):
            vi.validate_manifest(bad)


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b"\xff\xfe{\x00}\x00", "unsupported_encoding_utf16"),
        (b"\xff\xff\xff", "invalid_encoding"),
        (b"{not json", "malformed_json"),
        (b'{"schema_version": NaN}', "malformed_json"),
        (b'{"schema_version": 1, "schema_version": 1, "targets": []}', "malformed_json"),
        pytest.param(b"[" * 5000, "malformed_json", id="deep"),
        pytest.param(b"x" * (vi.MAX_MANIFEST_BYTES + 1), "file_too_large", id="too-large"),
    ],
)
def test_file_level_failures_use_fixed_codes(tmp_path: Path, payload: bytes, code: str) -> None:
    path = tmp_path / "m.json"
    path.write_bytes(payload)
    with pytest.raises(vi.ManifestError) as caught:
        vi.load_manifest(path)
    assert caught.value.code == code
    assert str(path) not in str(caught.value)


def test_a_utf8_bom_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "m.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(manifest()).encode())
    assert len(vi.load_manifest(path)["targets"]) == len(vi.FEATURES)


def test_missing_directory_and_symlink_inputs_are_refused(tmp_path: Path) -> None:
    with pytest.raises(vi.ManifestError) as missing:
        vi.load_manifest(tmp_path / "nope.json")
    assert missing.value.code == "file_unreadable"
    with pytest.raises(vi.ManifestError) as directory:
        vi.load_manifest(tmp_path)
    assert directory.value.code == "not_a_regular_file"
    target = write(tmp_path, manifest())
    link = tmp_path / "link.json"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not available on this host")
    with pytest.raises(vi.ManifestError) as linked:
        vi.load_manifest(link)
    assert linked.value.code == "not_a_regular_file"


def test_preflight_never_touches_network_credentials_or_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise AssertionError("offline preflight must not do this")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    import d2l_cli.config as config
    import d2l_cli.credentials as credentials
    import d2l_cli.session_store as session_store

    monkeypatch.setattr(config, "load_config", boom)
    monkeypatch.setattr(credentials, "get_credentials", boom, raising=False)
    monkeypatch.setattr(session_store.SessionStore, "__init__", boom)
    monkeypatch.delenv("D2L_CLI_BASE_URL", raising=False)
    report = vi.preflight_report(write(tmp_path, manifest()))
    assert report["network_activity"] == "none"
    assert report["credentials_accessed"] is False
    assert report["provider_compatibility"] == "not_assessed"
    assert report["live_validation_authorized"] is False
    assert report["manifest"] == {"status": "valid", "error_code": None, "targets": 11}


def test_preflight_cli_text_and_json(tmp_path: Path) -> None:
    ok = runner.invoke(cli.app, ["validate", "preflight", "--json"])
    assert ok.exit_code == 0
    assert json.loads(ok.stdout)["manifest"]["status"] == "not_supplied"
    text = runner.invoke(cli.app, ["validate", "preflight"])
    assert "not_assessed" in text.stdout
    bad = write(tmp_path, {"schema_version": 9, "targets": []})
    result = runner.invoke(cli.app, ["validate", "preflight", "--manifest", str(bad), "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["manifest"]["error_code"] == "unsupported_schema_version"
    assert str(bad) not in result.stdout + result.stderr


def test_inventory_cli_is_pure_json_and_manifest_flag_emits_a_valid_manifest() -> None:
    inv = runner.invoke(cli.app, ["validate", "inventory", "--json"])
    assert json.loads(inv.stdout)["provider_verification"] == "not_performed"
    man = runner.invoke(cli.app, ["validate", "inventory", "--manifest"])
    vi.validate_manifest(json.loads(man.stdout))
    text = runner.invoke(cli.app, ["validate", "inventory"])
    assert "ordinary batch NO" in text.stdout


def test_preflight_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    runner.invoke(cli.app, ["validate", "preflight", "--json"])
    runner.invoke(cli.app, ["validate", "inventory", "--json"])
    assert sorted(p.name for p in tmp_path.iterdir()) == before


@pytest.mark.parametrize(
    "args",
    [
        ["validate", "inventory", "--json"],
        ["validate", "inventory", "--manifest"],
        ["validate", "preflight", "--json"],
        ["validate", "report", "evidence.json", "--json"],
    ],
)
def test_every_validate_command_is_offline_and_credential_free(
    args: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Network, configuration, credentials and the session store are all booby-trapped."""
    import httpx

    import d2l_cli.config as config
    import d2l_cli.session_store as session_store

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("a validate command must stay offline")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    monkeypatch.setattr(httpx.Client, "send", boom)
    monkeypatch.setattr(config, "load_config", boom)
    monkeypatch.setattr(session_store.SessionStore, "__init__", boom)
    monkeypatch.setattr(cli, "_load_cli_config", boom)
    monkeypatch.setattr(cli, "_build_auth_service", boom)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "evidence.json").write_text(
        json.dumps({"schema_version": 1, "kind": "compatibility_evidence", "records": []}),
        encoding="utf-8",
    )
    before = sorted(p.name for p in tmp_path.iterdir())
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == before


# -- a manifest may add caveats but never remove one (audit finding) -------------------------


def test_a_fully_stripped_manifest_is_refused() -> None:
    """Regression: dropping every question, redaction and limitation was once accepted."""
    document = manifest()
    for target in document["targets"]:
        target["completeness_questions"] = []
        target["redaction_requirements"] = []
        target["limitations"] = []
    with pytest.raises(vi.ManifestError):
        vi.validate_manifest(document)


@pytest.mark.parametrize(
    ("field", "code"),
    [
        ("completeness_questions", "completeness_questions_dropped"),
        ("redaction_requirements", "redaction_requirements_dropped"),
        ("limitations", "limitations_dropped"),
    ],
)
@pytest.mark.parametrize("index", range(len(vi.FEATURES)))
def test_removing_any_single_required_item_is_refused(index: int, field: str, code: str) -> None:
    document = manifest()
    target = document["targets"][index]
    if not target[field]:
        pytest.skip("this feature has no required items in that field")
    target[field] = target[field][:-1]
    with pytest.raises(vi.ManifestError) as caught:
        vi.validate_manifest(document)
    assert caught.value.code == code


def test_adding_extra_caveats_is_allowed() -> None:
    document = manifest()
    target = document["targets"][0]
    target["limitations"] = sorted({*target["limitations"], "html_layout_may_change"})
    target["completeness_questions"] = sorted(
        {*target["completeness_questions"], "empty_response_is_not_proof_of_absence"}
    )
    assert vi.validate_manifest(document)["targets"][0]["limitations"] == target["limitations"]


@pytest.mark.parametrize("key", ["routes", "authorized_operations", "excluded_routes", "retries"])
def test_a_manifest_cannot_carry_routes_or_authorization_fields(key: str) -> None:
    document = manifest()
    document["targets"][0][key] = ["/d2l/anything"]
    with pytest.raises(vi.ManifestError) as caught:
        vi.validate_manifest(document)
    assert caught.value.code == "invalid_manifest"


def test_features_with_excluded_routes_must_keep_that_limitation() -> None:
    by = {e.feature: e for e in vi.INVENTORY}
    assert "excluded_routes_not_covered" in vi.required_limitations(by["discussions"])
    assert "excluded_routes_not_covered" not in vi.required_limitations(by["course_enumeration"])


# -- the inventory must match the provider source (drift guard) ------------------------------

PROVIDERS = Path(__file__).resolve().parents[1] / "src" / "d2l_cli" / "providers"


def test_every_inventory_route_appears_in_provider_source() -> None:
    source = "\n".join(p.read_text(encoding="utf-8") for p in PROVIDERS.glob("*.py"))
    for entry in vi.INVENTORY:
        for route in (*entry.routes, *entry.excluded_routes):
            static = [part for part in route.split("/") if part and "{" not in part]
            assert static, route
            joined = "/".join(static[-2:]) if len(static) > 1 else static[0]
            assert static[-1] in source, (entry.feature, route)
            if len(static) > 1:
                assert joined in source or static[-2] in source, (entry.feature, route)


def test_discussion_posts_are_listed_only_as_excluded_routes() -> None:
    entry = {e.feature: e for e in vi.INVENTORY}["discussions"]
    assert any(r.endswith("/posts/") for r in entry.excluded_routes)
    assert not any("posts" in r or "topics" in r for r in entry.routes)
