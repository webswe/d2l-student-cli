"""Content navigation (I1) and syllabus presentation (I3): fictional trees, local doubles."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.content_view import (
    count_tree,
    kind_category,
    kind_label,
    render_tree_text,
    safe_text,
    walk,
)
from d2l_cli.models.content import ContentNode, ContentTree
from d2l_cli.models.syllabus import ContentTopic, SyllabusCandidate, SyllabusSearch, TopicKind
from d2l_cli.providers.brightspace_content import parse_content_tree
from d2l_cli.syllabus_notes import syllabus_find_notes
from d2l_cli.syllabus_service import _file_name

runner = CliRunner()


def topic(tid: str, title: str, parent: str, kind: str = "File") -> ContentNode:
    return ContentNode(tid, title, parent, kind)


def module(mid: str, title: str, parent: str | None, *children: ContentNode) -> ContentNode:
    return ContentNode(mid, title, parent, "module", tuple(children))


def tree(*modules: ContentNode, count: int | None = None) -> ContentTree:
    total = 0
    stack = list(modules)
    while stack:
        node = stack.pop()
        total += 1
        stack.extend(node.children)
    return ContentTree("101", modules, total if count is None else count)


SAMPLE = tree(
    module(
        "1",
        "Week 1",
        None,
        topic("10", "Reading.pdf", "1"),
        topic("11", "Intro video", "1", "Link"),
        module("2", "Optional extras", "1"),
        module("3", "Deep", "1", topic("12", "Quiz 1", "3", "Quiz")),
    ),
    module("4", "Week 2", None),
)


# ------------------------------------------------------------------- rendering


def test_hierarchy_labels_indentation_and_empty_modules() -> None:
    text = render_tree_text(SAMPLE)
    assert text.splitlines() == [
        "Course 101 content: observed 4 module(s) and 3 topic(s); completeness unknown.",
        "Week 1 [module 1]",
        "  Reading.pdf [file 10]",
        "  Intro video [other: Link 11]",
        "  Optional extras [module 2]",
        "    (empty module)",
        "  Deep [module 3]",
        "    Quiz 1 [other: Quiz 12]",
        "Week 2 [module 4]",
        "  (empty module)",
        "Order is the provider's (topics before sub-modules); titles are untrusted text and "
        "no file was retrieved.",
    ]


def test_rendering_is_deterministic_and_does_not_mutate() -> None:
    assert render_tree_text(SAMPLE) == render_tree_text(SAMPLE)
    assert count_tree(SAMPLE).modules == 4 and count_tree(SAMPLE).deepest == 3


def test_unknown_empty_state_is_not_claimed_as_no_content() -> None:
    text = render_tree_text(tree())
    assert "observed 0 module(s) and 0 topic(s); completeness unknown" in text
    assert "not proof that the course has no content" in text


def test_depth_limit_hides_levels_explicitly() -> None:
    text = render_tree_text(SAMPLE, max_depth=1)
    assert "Reading.pdf" not in text and "Week 1 [module 1]" in text
    assert "... 5 item(s) below the depth limit" in text
    assert "Depth limit 1 hid 5 item(s)" in text
    full = render_tree_text(SAMPLE, max_depth=3)
    assert "Quiz 1" in full and "below the depth limit" not in full


def test_line_limit_reports_exactly_how_much_was_omitted() -> None:
    wide = tree(module("1", "Big", None, *(topic(str(100 + n), f"T{n}", "1") for n in range(50))))
    text = render_tree_text(wide, max_lines=10)
    lines = text.splitlines()
    shown = [line for line in lines if "[file" in line or "[module" in line]
    assert len(shown) == 10
    assert any("41 more item(s) not shown (--max-lines 10)" in line for line in lines)


@pytest.mark.parametrize("kwargs", [{"max_depth": 0}, {"max_depth": 11}, {"max_lines": 0}])
def test_invalid_bounds_are_rejected(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        render_tree_text(SAMPLE, **kwargs)


def test_titles_are_sanitized_bounded_and_url_free() -> None:
    hostile = tree(
        module(
            "1",
            "Mod\x1b]0;pwned\x07ule\u202e https://evil.test/x?token=abc",
            None,
            topic("2", "A" * 1000, "1"),
            topic("3", "", "1"),
            topic("4", "x", "1", "Weird\x1b[31m\u202eType"),
        )
    )
    text = render_tree_text(hostile)
    assert "\x1b" not in text and "\x07" not in text and "\u202e" not in text
    assert "evil.test" not in text and "token=abc" not in text
    assert "(untitled)" in text and "A" * 201 not in text
    assert "[other: Weird" in text


def test_kind_categories_are_evidence_bounded() -> None:
    assert kind_category(topic("1", "x", "0", " file ")) == "file"
    assert kind_category(topic("1", "x", "0", "FILE")) == "file"
    assert kind_category(topic("1", "x", "0", "Scorm")) == "other"
    assert kind_label(topic("1", "x", "0", "")) == "other"
    assert kind_category(module("1", "m", None)) == "module"
    assert safe_text("   ") == "(untitled)"


def test_walk_yields_provider_order_with_ancestor_trail() -> None:
    seen = [(n.id, depth, trail) for n, depth, trail in walk(SAMPLE)]
    assert seen[:3] == [
        ("1", 1, ()),
        ("10", 2, ("Week 1",)),
        ("11", 2, ("Week 1",)),
    ]
    assert [s[0] for s in seen] == ["1", "10", "11", "2", "3", "12", "4"]
    assert ("12", 3, ("Week 1", "Deep")) in seen


def test_maximum_depth_tree_renders_without_recursion() -> None:
    payload: dict[str, object] = {"ModuleId": 10, "Title": "leaf", "Topics": [], "Modules": []}
    for level in range(9, 0, -1):
        payload = {"ModuleId": level, "Title": f"L{level}", "Topics": [], "Modules": [payload]}
    parsed = parse_content_tree({"Modules": [payload]}, course_id="101")
    text = render_tree_text(parsed)
    assert text.count("[module") == 10 and "(empty module)" in text


def test_parsed_cycle_or_malformed_tree_never_reaches_the_renderer() -> None:
    from d2l_cli.client.errors import ProviderEndpointChangedError

    loop: dict[str, object] = {"ModuleId": 1, "Title": "loop", "Topics": [], "Modules": []}
    loop["Modules"] = [loop]
    with pytest.raises(ProviderEndpointChangedError):
        parse_content_tree({"Modules": [loop]}, course_id="101")


# -------------------------------------------------------------------------- CLI


class FakeContent:
    def __init__(self, result: ContentTree) -> None:
        self.result = result
        self.calls: list[str] = []

    def tree(self, course_id: str) -> ContentTree:
        self.calls.append(course_id)
        return self.result


class Auth:
    def header_provider(self) -> dict[str, str]:
        return {}


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> FakeContent:
    fake = FakeContent(SAMPLE)
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_content_service", lambda *_: fake)
    return fake


def test_cli_text_uses_the_outline_and_warns_about_completeness(wired: FakeContent) -> None:
    result = runner.invoke(cli.app, ["content", "tree", "--course", "101"])
    assert result.exit_code == 0 and "Reading.pdf [file 10]" in result.stdout
    assert "completeness is unknown" in result.stderr
    toc = runner.invoke(cli.app, ["content", "toc", "--course", "101", "--max-depth", "1"])
    assert "below the depth limit" in toc.stdout


def test_cli_json_contract_is_unchanged(wired: FakeContent) -> None:
    payload = json.loads(
        runner.invoke(cli.app, ["content", "tree", "--course", "101", "--json"]).stdout
    )
    assert set(payload) == {"content_tree"}
    body = payload["content_tree"]
    assert set(body) == {"course_id", "completeness", "node_count", "modules"}
    assert body["modules"][0]["children"][0] == {
        "id": "10",
        "title": "Reading.pdf",
        "parent_module_id": "1",
        "kind": "File",
        "children": [],
    }
    # Text-only options do not alter JSON.
    again = runner.invoke(
        cli.app, ["content", "tree", "--course", "101", "--json", "--max-depth", "1"]
    )
    assert json.loads(again.stdout) == payload


@pytest.mark.parametrize(
    "args",
    [
        ["--course", "abc"],
        ["--course", ""],
        ["--course", "1 2"],
        ["--course", "１２"],
        ["--course", "9" * 21],
        ["--course", "101", "--max-depth", "0"],
        ["--course", "101", "--max-depth", "11"],
        ["--course", "101", "--max-lines", "0"],
        ["--course", "101", "--max-lines", "5001"],
    ],
)
def test_invalid_options_exit_2_before_credentials(
    monkeypatch: pytest.MonkeyPatch, wired: FakeContent, args: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("credentials must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    result = runner.invoke(cli.app, ["content", "tree", *args])
    assert result.exit_code == 2 and result.stdout == "" and "error:" in result.stderr
    assert wired.calls == []


# ---------------------------------------------------------------------- syllabus


def make_topic(tid: str, title: str, kind: TopicKind = TopicKind.FILE, ext: str | None = "pdf"):
    return ContentTopic("101", tid, title, ("Start",), kind, ext, None)


def candidate(
    tid: str, reasons: tuple[str, ...], fetchable: bool, **kw: object
) -> SyllabusCandidate:
    return SyllabusCandidate(make_topic(tid, f"Syllabus {tid}", **kw), 100, reasons, fetchable)  # type: ignore[arg-type]


def test_find_notes_explain_status_without_provider_text() -> None:
    search = SyllabusSearch(
        "101",
        "1.90",
        (
            candidate("11", ("title_mentions_syllabus", "downloadable_document"), True),
            candidate("12", ("unsupported_file_type",), False, ext="pptx"),
            candidate("13", ("not_a_file",), False, kind=TopicKind.OTHER, ext=None),
            candidate("14", ("looks_like_an_acknowledgement",), True),
        ),
        None,
        40,
    )
    notes = syllabus_find_notes(search)
    joined = "\n".join(notes)
    assert "40 visible topic(s) were listed; 4 candidate(s), 2 downloadable." in joined
    assert (
        "no single candidate clearly leads; choose one yourself. Nothing was downloaded." in joined
    )
    assert "1 candidate file(s) are a type this CLI will not download" in joined
    assert "1 candidate(s) are not downloadable files" in joined
    assert "acknowledgement or form" in joined
    assert "Syllabus 1" not in joined  # titles never appear in notes


def test_find_notes_for_recommendation_and_empty_result() -> None:
    lead = SyllabusSearch(
        "101", "1.90", (candidate("11", ("downloadable_document",), True),), "11", 5
    )
    assert "topic 11 clearly leads" in "\n".join(syllabus_find_notes(lead))
    assert "--topic 11 --json" in "\n".join(syllabus_find_notes(lead))
    empty = syllabus_find_notes(SyllabusSearch("101", "1.90", (), None, 0))
    assert any("does not prove the course has no syllabus" in n for n in empty)
    assert any("no downloadable candidate" in n for n in empty)


def test_find_cli_prints_notes_on_stderr_and_keeps_rows_on_stdout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    search = SyllabusSearch(
        "101", "1.90", (candidate("11", ("downloadable_document",), True),), "11", 5
    )

    class Service:
        def find(self, course_id: str) -> SyllabusSearch:
            return search

    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_syllabus_service", lambda *_: Service())
    result = runner.invoke(cli.app, ["syllabus", "find", "--course", "101"])
    assert result.exit_code == 0
    assert result.stdout.startswith("* 11\t") and "note:" not in result.stdout
    assert "note: 5 visible topic(s) were listed" in result.stderr
    as_json = runner.invoke(cli.app, ["syllabus", "find", "--course", "101", "--json"])
    assert json.loads(as_json.stdout)["syllabus_search"]["recommended_topic_id"] == "11"
    assert "note:" not in as_json.stderr  # JSON mode stays quiet


@pytest.mark.parametrize(
    "args",
    [
        ["syllabus", "find", "--course", "abc"],
        ["syllabus", "fetch", "--course", "abc", "--topic", "1", "--json"],
        ["syllabus", "fetch", "--course", "101", "--topic", "x/../y", "--json"],
        ["syllabus", "fetch", "--course", "101", "--topic", "", "--json"],
    ],
)
def test_syllabus_ids_are_validated_before_credentials(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("credentials must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 2 and result.stdout == ""


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Course Syllabus", "Course Syllabus.pdf"),
        ("CON", "syllabus-CON.pdf"),
        ("nul", "syllabus-nul.pdf"),
        ("COM1", "syllabus-COM1.pdf"),
        ("lpt9", "syllabus-lpt9.pdf"),
        ("aux.v2", "syllabus-aux.v2.pdf"),
        ("###", "syllabus.pdf"),
        ("../../x", "x.pdf"),
        ("conference", "conference.pdf"),  # only the exact device names are reserved
    ],
)
def test_syllabus_file_names_never_use_reserved_device_names(title: str, expected: str) -> None:
    assert _file_name(title, "pdf") == expected
