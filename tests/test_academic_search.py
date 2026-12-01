"""`academic search`: cross-source local discovery over existing readers; fictional data only."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pytest

from d2l_cli import cli
from d2l_cli.client.errors import AuthExpiredError, ProviderEndpointChangedError
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.models.content import ContentNode, ContentTree
from tests.test_academic_views_cli import Auth, Reader, build, course, grade, run

RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character
BROKEN = ProviderEndpointChangedError("https://private.example/x?token=secret")


class FakeContent:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.trees: dict[str, ContentTree | Exception] = {}

    def tree(self, course_id: str) -> ContentTree:
        self.calls.append(course_id)
        value = self.trees.get(course_id, ContentTree(course_id, (), 0))
        if isinstance(value, Exception):
            raise value
        return value


def module(mid: str, title: str, parent: str | None, *children: ContentNode) -> ContentNode:
    return ContentNode(mid, title, parent, "module", tuple(children))


def topic(tid: str, title: str, parent: str, kind: str = "File") -> ContentNode:
    return ContentNode(tid, title, parent, kind)


def tree_of(cid: str, *modules: ContentNode) -> ContentTree:
    total, stack = 0, list(modules)
    while stack:
        node = stack.pop()
        total += 1
        stack.extend(node.children)
    return ContentTree(cid, modules, total)


def a(aid: str, cid: str, name: str, due: datetime | None = None) -> Assignment:
    return Assignment(aid, cid, name, None, None, due)


def note(nid: str, cid: str, title: str, body: str | None = None) -> Announcement:
    return Announcement(cid, nid, title, body, "/d2l/private/detail-ref")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> tuple[Reader, FakeContent]:
    service, courses, reader = build([course("1", "ART100"), course("2", "BIO200")])
    content = FakeContent()
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_snapshot_service", lambda *_: service)
    monkeypatch.setattr(cli, "_build_content_service", lambda *_: content)
    reader.assignments["1"] = (
        a("10", "1", "Research outline", datetime(2026, 12, 4, 9)),
        a("11", "1", "Quiz prep"),
    )
    reader.assignments["2"] = (a("20", "2", "Research paper"),)
    reader.grades["1"] = (
        grade("1", "Research proposal", g="9/10"),
        grade("1", "Research proposal"),
    )
    reader.announcements["2"] = (
        note("7", "2", "Lab safety", "Bring a RESEARCH notebook"),
        note("8", "2", "Research seminar"),
    )
    content.trees["1"] = tree_of(
        "1",
        module("1", "Week 1", None, topic("10", "Research reading.pdf", "1")),
    )
    content.trees["2"] = tree_of("2", module("5", "Unit", None, module("6", "Research notes", "5")))
    return reader, content


def search(*args: str) -> dict[str, object]:
    code, out, err = run("academic", "search", "--json", *args)
    assert code == 0, (out, err)
    return json.loads(out)  # type: ignore[no-any-return]


def titles(payload: dict[str, object]) -> list[tuple[str, str, str]]:
    return [
        (r["course"]["id"], r["source"], r["title"])  # type: ignore[index]
        for r in payload["results"]  # type: ignore[attr-defined]
    ]


# ------------------------------------------------------------------ matching


def test_default_sources_search_assignments_grades_and_announcements(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    payload = search("--query", "research")
    assert payload["requested_sources"] == ["assignments", "grades", "announcements"]
    assert payload["default_sources_used"] is True
    assert payload["not_requested_sources"] == ["content"]
    assert titles(payload) == [
        ("1", "assignments", "Research outline"),
        ("1", "grades", "Research proposal"),
        ("1", "grades", "Research proposal"),
        ("2", "assignments", "Research paper"),
        ("2", "announcements", "Lab safety"),  # matched in body only
        ("2", "announcements", "Research seminar"),
    ]
    assert content.calls == []  # content is opt-in: no tree read


def test_each_source_can_match_including_content(world: tuple[Reader, FakeContent]) -> None:
    payload = search("--query", "research", "--source", "content")
    assert titles(payload) == [
        ("1", "content", "Research reading.pdf"),
        ("2", "content", "Research notes"),
    ]
    first = payload["results"][0]  # type: ignore[index]
    assert first["context"] == "Week 1 | file"
    assert first["reference"] == {"kind": "content_id", "value": "10"}


def test_matches_across_all_four_sources_are_ordered_by_course_then_source(
    world: tuple[Reader, FakeContent],
) -> None:
    payload = search("--query", "research", "--source", "content", "--source", "assignments")
    assert [(c, s) for c, s, _ in titles(payload)] == [
        ("1", "assignments"),
        ("1", "content"),
        ("2", "assignments"),
        ("2", "content"),
    ]


def test_a_student_finds_an_assignment_without_knowing_the_course(
    world: tuple[Reader, FakeContent],
) -> None:
    payload = search("--query", "QUIZ PREP", "--source", "assignments")
    (hit,) = payload["results"]  # type: ignore[misc]
    assert hit["course"] == {"id": "1", "code": "ART100", "name": "Fictional Course 1"}
    assert hit["reference"] == {"kind": "assignment_id", "value": "11"}
    assert hit["context"] == "no recognized displayed due date"


def test_duplicate_grade_labels_stay_separate_and_positional(
    world: tuple[Reader, FakeContent],
) -> None:
    payload = search("--query", "proposal", "--source", "grades")
    refs = [r["reference"] for r in payload["results"]]  # type: ignore[attr-defined]
    assert refs == [{"kind": "position", "value": "0"}, {"kind": "position", "value": "1"}]
    _, text, _ = run("academic", "search", "--query", "proposal", "--source", "grades")
    assert "position 0 (positional, not an identity)" in text


def test_announcement_body_match_never_reveals_the_body_or_detail_reference(
    world: tuple[Reader, FakeContent],
) -> None:
    code, out, _ = run("academic", "search", "--query", "notebook", "--source", "announcements")
    assert code == 0 and "matched in body" in out
    assert "Bring a" not in out and "detail-ref" not in out
    payload = search("--query", "notebook", "--source", "announcements")
    assert payload["results"][0]["matched_in"] == ["body"]  # type: ignore[index]
    assert "detail" not in json.dumps(payload)


def test_unicode_compatibility_folding_matches(world: tuple[Reader, FakeContent]) -> None:
    reader, _ = world
    reader.assignments["1"] = (a("10", "1", "Résumé draft"),)
    assert titles(search("--query", "RÉSUMÉ", "--source", "assignments"))
    assert titles(search("--query", "ＤＲＡＦＴ", "--source", "assignments"))


# ------------------------------------------------------------------ completeness


def test_no_match_is_not_reported_as_absence(world: tuple[Reader, FakeContent]) -> None:
    code, out, _ = run("academic", "search", "--query", "zzzz")
    assert code == 0
    assert "does not prove the item does not exist" in out
    payload = search("--query", "zzzz")
    assert payload["matched_count"] == 0 and payload["partial"] is False


def test_unknown_completeness_is_carried_per_source(world: tuple[Reader, FakeContent]) -> None:
    payload = search("--query", "research", "--source", "content", "--source", "assignments")
    state = payload["courses"][0]["sources"]  # type: ignore[index]
    assert state["assignments"]["completeness"] == "unknown"
    assert state["content"]["completeness"] == "unknown"
    assert state["content"]["observed_count"] == 2 and state["content"]["matched_count"] == 1


def test_partial_failure_keeps_successes_and_marks_the_failed_source(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    reader.assignments["2"] = BROKEN
    content.trees["1"] = BROKEN
    code, out, err = run(
        "academic",
        "search",
        "--json",
        "--query",
        "research",
        "--source",
        "content",
        "--source",
        "assignments",
    )
    assert code == 0 and "some reads failed" in err
    payload = json.loads(out)
    assert payload["partial"] is True
    assert ("1", "assignments", "Research outline") in titles(payload)
    assert ("2", "content", "Research notes") in titles(payload)
    states = {c["course"]["id"]: c["sources"] for c in payload["courses"]}
    assert states["2"]["assignments"]["status"] == "failed"
    assert states["1"]["content"]["status"] == "failed"
    assert "private.example" not in out and "token" not in out
    _, text, _ = run(
        "academic",
        "search",
        "--query",
        "research",
        "--source",
        "content",
        "--source",
        "assignments",
    )
    assert "assignments: read failed (ProviderEndpointChangedError); not the same as empty" in text


def test_all_requested_reads_failing_exits_one_and_writes_no_report(
    world: tuple[Reader, FakeContent], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader, content = world
    reader.announcements["1"] = BROKEN
    reader.announcements["2"] = BROKEN
    assert run("academic", "search", "--query", "x", "--source", "announcements")[0] == 1
    monkeypatch.chdir(tmp_path)
    code, _, err = run(
        "academic", "search", "--query", "x", "--source", "announcements", "--output", "r.txt"
    )
    assert code == 1 and "no report written" in err and not (tmp_path / "r.txt").exists()


def test_authentication_expiry_is_fatal_not_swallowed(world: tuple[Reader, FakeContent]) -> None:
    reader, content = world
    content.trees["1"] = AuthExpiredError("expired")  # type: ignore[assignment]
    code, out, err = run("academic", "search", "--query", "research", "--source", "content")
    assert code != 0 and "private.example" not in out + err


def test_a_content_tree_for_the_wrong_course_is_a_failed_source(
    world: tuple[Reader, FakeContent],
) -> None:
    _, content = world
    content.trees["1"] = tree_of("999", module("1", "Research", None))
    payload = search("--query", "research", "--source", "content")
    states = {c["course"]["id"]: c["sources"]["content"]["status"] for c in payload["courses"]}  # type: ignore[attr-defined]
    assert states == {"1": "failed", "2": "success"}


# ------------------------------------------------------------------ request accounting


def test_service_calls_and_reads_match_the_requested_sources(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    payload = search("--query", "research")
    assert payload["service_calls"] == 1 + 2 * 3  # course list + 3 sources x 2 courses
    assert len(reader.calls) == 6 and content.calls == []
    reader.calls.clear()
    payload = search("--query", "research", "--source", "content", "--source", "grades")
    assert payload["service_calls"] == 1 + 2 + 2  # course list + grades x2 + content x2
    assert reader.calls == [("grades", "1"), ("grades", "2")]
    assert content.calls == ["1", "2"]


def test_content_only_makes_one_course_list_read_and_no_snapshot_sources(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    payload = search("--query", "research", "--source", "content")
    assert reader.calls == [] and content.calls == ["1", "2"]
    assert payload["service_calls"] == 3


def test_local_options_add_no_reads_and_no_source_is_read_twice(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    run(
        "academic",
        "search",
        "--query",
        "research",
        "--source",
        "content",
        "--source",
        "assignments",
    )
    baseline = (list(reader.calls), list(content.calls))
    reader.calls.clear(), content.calls.clear()
    run(
        "academic",
        "search",
        "--query",
        "research",
        "--source",
        "content",
        "--source",
        "assignments",
        "--limit",
        "1",
        "--format",
        "markdown",
        "--course",
        "ART100",
    )
    assert reader.calls == [("assignments", "1")] and content.calls == ["1"]
    assert len(set(baseline[0])) == len(baseline[0]) and len(set(baseline[1])) == len(baseline[1])


def test_course_selection_limits_reads(world: tuple[Reader, FakeContent]) -> None:
    reader, content = world
    payload = search("--query", "research", "--course", "BIO200", "--source", "content")
    assert payload["course_count"] == 1 and content.calls == ["2"]


# ------------------------------------------------------------------ limits and output


def test_limit_bounds_results_but_not_the_match_count(world: tuple[Reader, FakeContent]) -> None:
    payload = search("--query", "research", "--limit", "2")
    assert payload["returned_count"] == 2 and payload["matched_count"] == 6
    assert payload["omitted_by_limit"] == 4
    _, out, _ = run("academic", "search", "--query", "research", "--limit", "2")
    assert "4 more match(es) omitted by --limit." in out


def test_large_result_sets_are_bounded_and_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    service, _, reader = build([course(str(n), f"C{n}") for n in range(1, 21)])
    content = FakeContent()
    for attr, value in (
        ("_load_cli_config", lambda: object()),
        ("_build_auth_service", lambda _: Auth()),
        ("_build_snapshot_service", lambda *_: service),
        ("_build_content_service", lambda *_: content),
    ):
        monkeypatch.setattr(cli, attr, value)
    for n in range(1, 21):
        cid = str(n)
        reader.assignments[cid] = tuple(
            a(str(n * 1000 + k), cid, f"Research task {k}") for k in range(100)
        )
        reader.grades[cid] = tuple(grade(cid, f"Research item {k}") for k in range(100))
        reader.announcements[cid] = tuple(
            note(str(n * 1000 + k), cid, f"Research note {k}") for k in range(100)
        )
        content.trees[cid] = tree_of(
            cid,
            module(
                "1", "M", None, *[topic(str(k + 10), f"Research file {k}", "1") for k in range(100)]
            ),
        )
    started = time.perf_counter()
    code, out, _ = run(
        "academic",
        "search",
        "--json",
        "--query",
        "research",
        "--max-courses",
        "20",
        "--source",
        "assignments",
        "--source",
        "grades",
        "--source",
        "announcements",
        "--source",
        "content",
        "--limit",
        "200",
    )
    assert code == 0
    payload = json.loads(out)
    assert payload["matched_count"] == 20 * 400 and payload["returned_count"] == 200
    assert time.perf_counter() - started < 10


def test_markdown_and_text_neutralize_hostile_provider_text(
    world: tuple[Reader, FakeContent],
) -> None:
    reader, content = world
    hostile = f"x{RLO}[evil](javascript:alert(1))\x1b[31m <script>research https://evil.example/p"
    reader.assignments["1"] = (a("10", "1", hostile),)
    reader.announcements["2"] = (note("7", "2", "Plain", hostile),)
    content.trees["1"] = tree_of("1", module("1", hostile, None, topic("2", hostile, "1")))
    for fmt in ("text", "markdown"):
        code, out, _ = run(
            "academic",
            "search",
            "--query",
            "research",
            "--source",
            "assignments",
            "--source",
            "announcements",
            "--source",
            "content",
            "--format",
            fmt,
        )
        assert code == 0 and RLO not in out and "\x1b" not in out and "evil.example" not in out
        if fmt == "markdown":
            assert "<script>" not in out and "](javascript" not in out


def test_json_stdout_is_pure_and_never_echoes_the_query(world: tuple[Reader, FakeContent]) -> None:
    code, out, _ = run("academic", "search", "--json", "--query", "UniqueNeedleText")
    assert code == 0 and out.count("\n") == 1
    assert "uniqueneedletext" not in out.lower()


def test_report_export_matches_the_in_memory_renderer(
    world: tuple[Reader, FakeContent], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _, shown, _ = run("academic", "search", "--query", "research", "--format", "markdown")
    code, _, err = run(
        "academic", "search", "--query", "research", "--format", "markdown", "--output", "found.md"
    )
    assert code == 0 and "Wrote" in err
    exported = (tmp_path / "found.md").read_text(encoding="utf-8")
    strip = lambda t: "\n".join(x for x in t.splitlines() if not x.startswith("Generated:"))  # noqa: E731
    assert strip(exported) == strip(shown)
    again = run(
        "academic", "search", "--query", "research", "--format", "markdown", "--output", "found.md"
    )
    assert again[0] != 0  # never overwrites
    assert run("academic", "search", "--query", "research", "--output", "found.json")[0] == 2


# ------------------------------------------------------------------ validation


@pytest.mark.parametrize(
    "args",
    [
        ["--query", ""],
        ["--query", "x" * 101],
        ["--query", f"a{RLO}b"],
        ["--query", "x", "--source", "quizzes"],
        ["--query", "x", "--source", "grades", "--source", "grades"],
        ["--query", "x", "--source", "Content"],
        ["--query", "x", "--limit", "0"],
        ["--query", "x", "--limit", "201"],
        ["--query", "x", "--format", "html"],
        ["--query", "x", "--json", "--format", "markdown"],
        ["--query", "x", "--max-courses", "21"],
        ["--query", "x", "--course", ""],
        ["--query", "x", "--output", "r.exe"],
    ],
)
def test_invalid_options_fail_before_config_or_credentials(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("config, credentials or services must not be touched")

    for name in (
        "_load_cli_config",
        "_build_auth_service",
        "_build_snapshot_service",
        "_build_content_service",
    ):
        monkeypatch.setattr(cli, name, forbidden)
    assert run("academic", "search", *args)[0] == 2


def test_missing_query_is_a_usage_error() -> None:
    assert run("academic", "search")[0] == 2


def test_existing_commands_keep_their_contracts(world: tuple[Reader, FakeContent]) -> None:
    dash = json.loads(run("assignments", "dashboard", "--json")[1])
    assert dash["kind"] == "assignments_dashboard" and dash["schema_version"] == 1
    overview = json.loads(run("student", "overview", "--json")[1])
    assert overview["kind"] == "student_overview" and "requested_sources" not in overview
