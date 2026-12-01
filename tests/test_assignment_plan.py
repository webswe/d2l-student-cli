"""`assignments plan`: displayed-date grouping, partial sources, safety and request accounting."""

from __future__ import annotations

import json
import time
from datetime import datetime

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import ProviderEndpointChangedError
from d2l_cli.models.assignment import Assignment
from tests.test_academic_views_cli import Auth, Reader, build, course, run

RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


def wire(monkeypatch: pytest.MonkeyPatch, *courses: object) -> Reader:
    service, _, reader = build(list(courses))  # type: ignore[arg-type]
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    return reader


def a(aid: str, cid: str, name: str, due: datetime | None = None) -> Assignment:
    return Assignment(aid, cid, name, None, None, due)


def plan(*args: str) -> dict[str, object]:
    code, out, _ = run("assignments", "plan", "--json", *args)
    assert code == 0, out
    return json.loads(out)  # type: ignore[no-any-return]


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    rdr = wire(monkeypatch, course("1", "ART100"), course("2", "BIO200"))
    rdr.assignments["1"] = (
        a("10", "1", "Essay", datetime(2026, 12, 5, 23, 59)),
        a("11", "1", "Undated project"),
        a("12", "1", "Outline", datetime(2026, 12, 1, 9, 0)),
    )
    rdr.assignments["2"] = (
        a("20", "2", "Lab", datetime(2026, 12, 1, 8, 0)),
        a("21", "2", "Lab", datetime(2026, 12, 1, 8, 0)),
    )
    return rdr


# ---------------------------------------------------------------- grouping and order


def test_groups_by_displayed_date_in_ascending_order_with_stable_ties(reader: Reader) -> None:
    payload = plan()
    groups = payload["groups"]  # type: ignore[index]
    assert [g["displayed_date"] for g in groups] == ["2026-12-01", "2026-12-05"]
    first = [(i["course"]["id"], i["id"]) for i in groups[0]["items"]]
    # 08:00 before 09:00; equal instants keep course then provider order (duplicate names kept).
    assert first == [("2", "20"), ("2", "21"), ("1", "12")]
    assert [i["id"] for i in payload["unrecognized_items"]] == ["11"]  # type: ignore[index]
    assert payload["kind"] == "assignments_plan"
    assert payload["schema_version"] == 1
    assert payload["provider_totals_verified"] is False


def test_counts_are_observed_and_consistent(reader: Reader) -> None:
    payload = plan()
    assert payload["observed_assignment_count"] == 5
    assert payload["shown_item_count"] == 5
    assert payload["recognized_due_date_count"] == 4
    assert payload["unrecognized_due_date_count"] == 1
    assert payload["distinct_displayed_date_count"] == 2
    assert payload["omitted_by_limit"] == 0


def test_group_by_course_keeps_course_order_and_dates(reader: Reader) -> None:
    payload = plan("--group-by", "course")
    groups = payload["groups"]  # type: ignore[index]
    assert [g["course"]["id"] for g in groups] == ["1", "2"]
    assert [d["displayed_date"] for d in groups[0]["date_groups"]] == ["2026-12-01", "2026-12-05"]
    assert [i["id"] for i in groups[0]["unrecognized_items"]] == ["11"]
    assert groups[1]["unrecognized_items"] == []


def test_limit_keeps_earliest_dates_then_unrecognized_in_both_groupings(reader: Reader) -> None:
    by_date = plan("--limit", "4")
    by_course = plan("--limit", "4", "--group-by", "course")
    for payload in (by_date, by_course):
        assert payload["shown_item_count"] == 4
        assert payload["omitted_by_limit"] == 1
        assert payload["unrecognized_due_date_count"] == 0  # unrecognized go after dated rows
    ids = [i["id"] for g in by_date["groups"] for i in g["items"]]  # type: ignore[attr-defined]
    assert ids == ["20", "21", "12", "10"]


def test_month_boundary_and_equal_dates_group_separately() -> None:
    from d2l_cli.assignment_plan import assignments_plan_json
    from d2l_cli.snapshot_service import SnapshotService
    from tests.test_academic_views_cli import Reader as R

    service, _, rdr = build([course("1", "ART100")])
    rdr.assignments["1"] = (
        a("1", "1", "Dec first", datetime(2026, 12, 1, 0, 0)),
        a("2", "1", "Nov last", datetime(2026, 11, 30, 23, 59)),
    )
    assert isinstance(service, SnapshotService) and isinstance(rdr, R)
    snapshot = service.get_snapshot(sources=("assignments",), provider_order=True)
    payload = assignments_plan_json(snapshot)
    assert [g["displayed_date"] for g in payload["groups"]] == ["2026-11-30", "2026-12-01"]


def test_dst_gap_and_fold_wall_clock_values_are_grouped_as_displayed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.assignments["1"] = (
        a("1", "1", "Spring gap", datetime(2026, 3, 8, 2, 30)),  # nonexistent in US zones
        a("2", "1", "Fall fold", datetime(2026, 11, 1, 1, 30)),  # ambiguous in US zones
    )
    payload = plan()
    assert [g["displayed_date"] for g in payload["groups"]] == ["2026-03-08", "2026-11-01"]  # type: ignore[attr-defined]
    assert payload["groups"][0]["items"][0]["due_date"] == "2026-03-08T02:30:00"  # type: ignore[index]


# ---------------------------------------------------------------- date semantics


@pytest.mark.parametrize("fmt", [[], ["--format", "markdown"]])
def test_text_never_makes_deadline_claims_or_uses_today(reader: Reader, fmt: list[str]) -> None:
    code, out, _ = run("assignments", "plan", *fmt)
    assert code == 0
    lowered = out.lower()
    body = " ".join(x for x in lowered.splitlines() if not x.startswith("dates are provider"))
    for forbidden in ("overdue", "due today", "due tomorrow", "late", "countdown", "days left"):
        assert forbidden not in body
    assert "not that there is no deadline" in lowered
    assert "Date not recognized (1)" in out
    assert (
        "Of the 5 shown: 4 with a recognized displayed due date on 2 distinct date(s), 1 with none."
        in out
    )


def test_unrecognized_section_is_labeled_not_as_having_no_deadline(reader: Reader) -> None:
    _, out, _ = run("assignments", "plan")
    assert "Date not recognized" in out
    assert "no deadline" in out  # only inside the explanatory note


def test_output_does_not_depend_on_the_system_clock(
    reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = run("assignments", "plan")[1]
    monkeypatch.setattr(time, "time", lambda: 4_000_000_000.0)
    after = run("assignments", "plan")[1].replace("Generated:", "Generated:")
    strip = lambda t: "\n".join(x for x in t.splitlines() if not x.startswith("Generated:"))  # noqa: E731
    assert strip(before) == strip(after)


# ---------------------------------------------------------------- empty, filters, failures


def test_one_course_with_no_assignments_is_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    wire(monkeypatch, course("1", "ART100"))
    code, out, _ = run("assignments", "plan")
    assert code == 0
    assert "No assignments to show." in out


def test_single_assignment(monkeypatch: pytest.MonkeyPatch) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.assignments["1"] = (a("1", "1", "Only", datetime(2026, 12, 4, 17, 0)),)
    payload = plan()
    assert payload["shown_item_count"] == 1
    assert payload["unrecognized_items"] == []


def test_filters_that_hide_everything_do_not_claim_nothing_exists(reader: Reader) -> None:
    code, out, _ = run("assignments", "plan", "--search", "zzz")
    assert code == 0
    assert "hidden by them (not a sign that none exist)" in out
    assert "No assignments to show." not in out


def test_due_date_filter_and_search(reader: Reader) -> None:
    assert plan("--due-date", "unrecognized")["shown_item_count"] == 1
    assert plan("--due-date", "recognized")["unrecognized_due_date_count"] == 0
    assert plan("--search", "lab")["shown_item_count"] == 2


def test_partial_failure_keeps_successes_and_marks_failure(reader: Reader) -> None:
    reader.assignments["2"] = BROKEN
    code, out, err = run("assignments", "plan", "--json")
    assert code == 0
    payload = json.loads(out)
    assert payload["partial"] is True
    assert payload["observed_assignment_count"] == 3
    statuses = {c["course"]["id"]: c["source"]["status"] for c in payload["courses"]}
    assert statuses == {"1": "success", "2": "failed"}
    assert "some course reads failed" in err
    assert "private.example" not in out and "token" not in out
    _, text, _ = run("assignments", "plan")
    assert "BIO200: read failed" in text and "not the same as empty" in text


def test_every_course_failing_uses_established_failure_exit(reader: Reader) -> None:
    reader.assignments["1"] = BROKEN
    reader.assignments["2"] = BROKEN
    code, out, _ = run("assignments", "plan")
    assert code == 1
    assert "failed to read" in out or "read failed" in out
    assert "No assignments to show." not in out


def test_source_status_filter_hides_courses_without_changing_observed(reader: Reader) -> None:
    reader.assignments["2"] = BROKEN
    payload = plan("--source-status", "success")
    assert [c["course"]["id"] for c in payload["courses"]] == ["1"]  # type: ignore[attr-defined]
    assert payload["partial"] is True


# ---------------------------------------------------------------- safety


def test_hostile_and_unicode_titles_are_inert(monkeypatch: pytest.MonkeyPatch) -> None:
    rdr = wire(monkeypatch, course("1", "ART100"))
    rdr.assignments["1"] = (
        a("1", "1", f"x{RLO}[evil](javascript:alert(1))\x1b[31m<script>", datetime(2026, 12, 4)),
        a("2", "1", "Résumé 提出 ✓", None),
    )
    for fmt in ("text", "markdown"):
        code, out, _ = run("assignments", "plan", "--format", fmt)
        assert code == 0
        assert RLO not in out and "\x1b" not in out
        if fmt == "markdown":  # plain text is not interpreted; Markdown must be inert
            assert "](javascript" not in out
            assert "<script>" not in out
    text = run("assignments", "plan")[1]
    assert "Résumé" in text or "R\\xe9sum\\xe9" in text  # escaped on a non-UTF-8 console


def test_json_stdout_is_pure_and_deterministic(reader: Reader) -> None:
    first = run("assignments", "plan", "--json")
    second = run("assignments", "plan", "--json")
    a1, a2 = json.loads(first[1]), json.loads(second[1])
    a1.pop("generated_at"), a2.pop("generated_at")
    assert a1 == a2
    assert first[1].count("\n") == 1


def test_invalid_options_fail_before_config_or_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli, "_load_cli_config", lambda: (_ for _ in ()).throw(AssertionError("no"))
    )
    for args in (
        ["--group-by", "week"],
        ["--due-date", "overdue"],
        ["--limit", "0"],
        ["--limit", "501"],
        ["--search", ""],
        ["--source-status", "x"],
        ["--format", "html"],
        ["--json", "--format", "markdown"],
        ["--max-courses", "21"],
    ):
        assert run("assignments", "plan", *args)[0] == 2, args


def test_local_options_add_no_provider_requests(reader: Reader) -> None:
    run("assignments", "plan")
    baseline = list(reader.calls)
    assert baseline == [("assignments", "1"), ("assignments", "2")]  # one read per course only
    reader.calls.clear()
    run(
        "assignments",
        "plan",
        "--group-by",
        "course",
        "--search",
        "lab",
        "--limit",
        "1",
        "--due-date",
        "recognized",
        "--format",
        "markdown",
    )
    assert reader.calls == baseline


def test_large_workload_is_bounded_and_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    rdr = wire(monkeypatch, *[course(str(n), f"C{n}") for n in range(1, 21)])
    for n in range(1, 21):
        rdr.assignments[str(n)] = tuple(
            a(
                str(n * 100 + k),
                str(n),
                f"Task {k}",
                datetime(2026, 12, 1 + k % 28, k % 24) if k % 5 else None,
            )
            for k in range(25)
        )
    started = time.perf_counter()
    payload = plan("--max-courses", "20")
    assert payload["observed_assignment_count"] == 500
    assert payload["shown_item_count"] == 500
    code, out, _ = run("assignments", "plan", "--max-courses", "20", "--limit", "50")
    assert code == 0 and "omitted by --limit" in out
    assert time.perf_counter() - started < 5


def test_existing_dashboard_output_is_unchanged_by_plan(reader: Reader) -> None:
    payload = json.loads(run("assignments", "dashboard", "--json")[1])
    assert payload["kind"] == "assignments_dashboard"
    assert payload["schema_version"] == 1
