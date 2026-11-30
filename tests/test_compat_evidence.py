"""Closed evidence model: adversarial fictional inputs must never be serializable."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli import compat_evidence as ce

runner = CliRunner()
TODAY = date(2026, 11, 30)

HOSTILE = [
    "Ada Lovelace",
    "grade: 97.5%",
    "Cookie: d2lSessionVal=abc123",
    "Authorization: Bearer eyJ.fake.token",
    "https://school.example.edu/d2l/home/12345",
    "<html><body>Assignment 1</body></html>",
    "\x1b[31mred\x1b[0m",
    "x" * 100_000,
    "password=hunter2",
]


def good(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "feature": "content_toc",
        "tenant_alias": "tenant-a",
        "validated_on": TODAY,
        "response_class": "success_json",
        "http_status_class": "2xx",
        "expected_field_observed": "yes",
        "parser_outcome": "compatible",
        "result_shape": "non_empty",
        "today": TODAY,
    }
    base.update(overrides)
    return base


def test_a_valid_observation_serializes_only_closed_values() -> None:
    recorder = ce.EvidenceRecorder()
    recorder.record(ce.make_observation(**good(advertised_le_version="1.95")))
    document = recorder.document()
    record = document["records"][0]
    assert set(record) == set(ce._FIELDS)
    assert document["schema_version"] == 1
    assert record["advertised_le_version"] == "1.95"
    assert json.loads(json.dumps(document)) == document


@pytest.mark.parametrize(
    "field",
    [
        "feature",
        "tenant_alias",
        "response_class",
        "http_status_class",
        "expected_field_observed",
        "pagination_evidence",
        "completeness_marker",
        "parser_outcome",
        "result_shape",
        "error_category",
        "advertised_le_version",
    ],
)
@pytest.mark.parametrize("hostile", [pytest.param(v, id=f"h{i}") for i, v in enumerate(HOSTILE)])
def test_hostile_strings_are_rejected_in_every_field(field: str, hostile: str) -> None:
    with pytest.raises(ce.EvidenceError) as caught:
        ce.make_observation(**good(**{field: hostile}))
    assert hostile[:20] not in str(caught.value) and hostile[:20] not in caught.value.code


def test_limitations_only_accept_the_closed_vocabulary() -> None:
    for bad in (
        HOSTILE,
        ("a",) * 2,
        tuple(["tenant_scoped_evidence"] * 2),
        ["tenant_scoped_evidence"],
    ):
        with pytest.raises(ce.EvidenceError):
            ce.make_observation(**good(limitations=bad))
    with pytest.raises(ce.EvidenceError):
        ce.make_observation(**good(limitations=tuple(ce.LIMITATIONS) * 2))


def test_there_is_no_way_to_attach_extra_or_raw_fields() -> None:
    with pytest.raises(TypeError):
        ce.make_observation(**good(raw_body="<html>Ada</html>"))  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        ce.make_observation(**good(notes="free text"))  # type: ignore[call-arg]
    recorder = ce.EvidenceRecorder()
    for raw in ({"feature": "content_toc"}, "text", b"bytes", None, good()):
        with pytest.raises(ce.EvidenceError):
            recorder.record(raw)  # type: ignore[arg-type]
    assert recorder.observations == ()


@pytest.mark.parametrize(
    "overrides",
    [
        {"validated_on": "2026-11-30"},
        {"validated_on": TODAY + timedelta(days=30)},
        {"validated_on": date(2019, 1, 1)},
        {"requests_made": 11},
        {"requests_made": -1},
        {"requests_made": True},
        {"requests_made": 1.0},
        {"advertised_le_version": "1.95.3"},
        {"advertised_le_version": 1.95},
        {"tenant_alias": "school"},
        {"tenant_alias": "tenant-" + "a" * 13},
        {"tenant_alias": "Tenant-A"},
    ],
)
def test_bounded_scalars_are_enforced(overrides: dict[str, Any]) -> None:
    with pytest.raises(ce.EvidenceError):
        ce.make_observation(**good(**overrides))


def test_inconsistent_records_are_refused() -> None:
    with pytest.raises(ce.EvidenceError):  # success with an error category
        ce.make_observation(**good(error_category="network"))
    with pytest.raises(ce.EvidenceError):  # failure that claims a compatible parse
        ce.make_observation(
            **good(response_class="forbidden", http_status_class="4xx", error_category="permission")
        )
    with pytest.raises(ce.EvidenceError):  # not attempted but requests made
        ce.make_observation(
            **good(
                response_class="not_attempted",
                http_status_class="none",
                expected_field_observed="unknown",
                parser_outcome="not_run",
                result_shape="not_applicable",
            )
        )


def test_the_recorder_is_bounded_and_memory_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    recorder = ce.EvidenceRecorder()
    item = ce.make_observation(**good())
    for _ in range(ce.MAX_OBSERVATIONS):
        recorder.record(item)
    with pytest.raises(ce.EvidenceError):
        recorder.record(item)
    recorder.document()
    assert list(tmp_path.iterdir()) == []


def evidence_file(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def valid_document(**overrides: Any) -> dict[str, Any]:
    return ce.evidence_document([ce.make_observation(**good(**overrides))])


def test_parse_round_trips_valid_evidence(tmp_path: Path) -> None:
    document = valid_document()
    assert ce.evidence_document(ce.load_evidence(evidence_file(tmp_path, document))) == document


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(schema_version=2),
        lambda d: d.update(schema_version=True),
        lambda d: d.update(extra={"raw": "<html>Ada</html>"}),
        lambda d: d.update(kind="other"),
        lambda d: d["records"][0].update(raw_response={"title": "Ada"}),
        lambda d: d["records"][0].update(feature={"nested": ["x"]}),
        lambda d: d["records"][0].update(validated_on="not-a-date"),
        lambda d: d["records"][0].update(validated_on="2026-13-45"),
        lambda d: d["records"][0].update(limitations={"a": 1}),
        lambda d: d["records"][0].update(limitations=["Ada Lovelace"]),
        lambda d: d["records"][0].pop("parser_outcome"),
        lambda d: d.update(records="x"),
        lambda d: d.update(records=[1]),
        lambda d: d.update(records=d["records"] * (ce.MAX_OBSERVATIONS + 1)),
    ],
)
def test_loading_rejects_unknown_versions_extra_keys_and_nested_structures(
    tmp_path: Path, mutate: Any
) -> None:
    document = valid_document()
    mutate(document)
    with pytest.raises(ce.EvidenceError):
        ce.load_evidence(evidence_file(tmp_path, document))


def test_loading_is_size_bounded_and_rejects_non_utf8(tmp_path: Path) -> None:
    path = tmp_path / "e.json"
    path.write_bytes(b"x" * (ce.MAX_EVIDENCE_BYTES + 1))
    with pytest.raises(ce.EvidenceError) as big:
        ce.load_evidence(path)
    assert big.value.code == "file_too_large"
    path.write_bytes(b"\xff\xfe[\x00]\x00")
    with pytest.raises(ce.EvidenceError) as utf16:
        ce.load_evidence(path)
    assert utf16.value.code == "unsupported_encoding_utf16"


def test_report_distinguishes_failure_unknown_and_compatible_and_never_claims_completeness() -> (
    None
):
    ok = ce.make_observation(**good())
    empty = ce.make_observation(**good(feature="calendar", result_shape="empty"))
    failed = ce.make_observation(
        **good(
            feature="quizzes",
            response_class="forbidden",
            http_status_class="4xx",
            expected_field_observed="no",
            parser_outcome="not_run",
            result_shape="not_applicable",
            error_category="permission",
        )
    )
    skipped = ce.make_observation(
        **good(
            feature="discussions",
            response_class="not_attempted",
            http_status_class="none",
            expected_field_observed="unknown",
            parser_outcome="not_run",
            result_shape="not_applicable",
            requests_made=0,
        )
    )
    report = ce.compatibility_report([ok, empty, failed, skipped])
    by = {f["feature"]: f for f in report["features"]}
    assert by["content_toc"]["observations"][0]["outcome"] == "observed_parser_compatible"
    assert by["content_toc"]["observations"][0]["completeness"] == "not_established"
    assert by["calendar"]["observations"][0]["empty_result_not_proof_of_absence"] is True
    assert by["quizzes"]["observations"][0]["outcome"] == "failed"
    assert by["discussions"]["observations"][0]["outcome"] == "unknown"
    assert by["announcements"]["status"] == "no_new_evidence"
    assert by["announcements"]["baseline_evidence_class"] == "provider_observed_single_tenant"
    text = ce.render_report_text(report)
    observation_lines = [ln for ln in text.splitlines() if ln.startswith("    tenant-")]
    assert observation_lines
    for line in observation_lines:
        assert "verified" not in line.lower()
        assert "complete" not in line.replace("completeness not_established", "")


def test_report_keeps_tenants_separate() -> None:
    a = ce.make_observation(**good(tenant_alias="tenant-a"))
    b = ce.make_observation(
        **good(
            tenant_alias="tenant-b",
            response_class="malformed",
            http_status_class="2xx",
            error_category="malformed_response",
            expected_field_observed="no",
            parser_outcome="not_run",
            result_shape="not_applicable",
        )
    )
    report = ce.compatibility_report([b, a])
    toc = {f["feature"]: f for f in report["features"]}["content_toc"]["observations"]
    assert [(o["tenant_alias"], o["outcome"]) for o in toc] == [
        ("tenant-a", "observed_parser_compatible"),
        ("tenant-b", "failed"),
    ]


def test_report_cli_text_json_and_fixed_errors(tmp_path: Path) -> None:
    path = evidence_file(tmp_path, valid_document())
    as_json = runner.invoke(cli.app, ["validate", "report", str(path), "--json"])
    assert as_json.exit_code == 0
    assert json.loads(as_json.stdout)["kind"] == "compatibility_report"
    text = runner.invoke(cli.app, ["validate", "report", str(path)])
    assert "tenant-a" in text.stdout and "observed_parser_compatible" in text.stdout
    bad = evidence_file(tmp_path, {"schema_version": 7})
    failure = runner.invoke(cli.app, ["validate", "report", str(bad)])
    assert failure.exit_code == 1
    assert "unsupported_schema_version" in failure.stderr
    assert str(bad) not in failure.stdout + failure.stderr
    assert not any(p.name != "evidence.json" for p in tmp_path.iterdir())
