"""Local content search: fictional trees, no provider access, no downloads."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.content_search import (
    content_search_json,
    render_content_search_text,
    search_content,
)
from d2l_cli.models.content import ContentNode, ContentTree
from d2l_cli.text_search import validate_search_text

runner = CliRunner()


def topic(tid: str, title: str, parent: str, kind: str = "File") -> ContentNode:
    return ContentNode(tid, title, parent, kind)


def module(mid: str, title: str, parent: str | None, *children: ContentNode) -> ContentNode:
    return ContentNode(mid, title, parent, "module", tuple(children))


def tree(*modules: ContentNode) -> ContentTree:
    total, stack = 0, list(modules)
    while stack:
        node = stack.pop()
        total += 1
        stack.extend(node.children)
    return ContentTree("101", modules, total)


SAMPLE = tree(
    module(
        "1",
        "Week 1: Reading",
        None,
        topic("10", "Reading list.pdf", "1"),
        topic("11", "READING quiz", "1", "Quiz"),
        module("2", "Lecture notes", "1", topic("12", "Notes on reading", "2")),
    ),
    module("3", "Week 2", None, topic("13", "Lecture slides", "3", "Link")),
    module("4", "Éléments de cours", None, topic("14", "Syllabus (FR)", "4")),
)


def run(**kwargs: object):
    return search_content(SAMPLE, **kwargs)  # type: ignore[arg-type]


def ids(result) -> list[str]:  # type: ignore[no-untyped-def]
    return [m.node_id for m in result.matches]


def test_title_search_is_case_insensitive_and_keeps_provider_order() -> None:
    result = run(query=validate_search_text("READING"))
    assert ids(result) == ["1", "10", "11", "12"]
    assert result.matched_count == 4 and result.observed_node_count == 9


def test_unicode_and_compatibility_forms_match() -> None:
    assert ids(run(query=validate_search_text("éLÉMENTS"))) == ["4"]
    assert ids(run(query=validate_search_text("ＬＥＣＴＵＲＥ"))) == ["2", "13"]


def test_type_filters_and_combinations() -> None:
    assert ids(run(kinds=("module",))) == ["1", "2", "3", "4"]
    assert ids(run(kinds=("file",))) == ["10", "12", "14"]
    assert ids(run(kinds=("other",))) == ["11", "13"]
    assert ids(run(query="reading", kinds=("file", "other"))) == ["10", "11", "12"]
    link = run(kinds=("other",)).matches[1]
    assert link.provider_type == "Link" and link.category == "other"


def test_path_depth_and_parent_are_reported() -> None:
    match = next(m for m in run(query="notes on").matches)
    assert match.path == ("Week 1: Reading", "Lecture notes") and match.depth == 3
    assert match.parent_module_id == "2"
    top = run(query="week 2").matches[0]
    assert top.path == () and top.depth == 1


def test_a_topic_is_not_matched_through_its_parent_title() -> None:
    assert ids(run(query="week 2")) == ["3"]  # the topic inside "Week 2" is not a match


def test_limit_bounds_results_but_not_the_match_count() -> None:
    result = run(query="reading", limit=2)
    assert ids(result) == ["1", "10"]
    assert result.matched_count == 4 and result.limit == 2
    assert "2 more match(es) not shown (--limit 2)" in render_content_search_text(result)


def test_no_match_is_reported_as_unknown_not_absent() -> None:
    result = run(query="zzz")
    assert result.matches == () and result.matched_count == 0
    text = render_content_search_text(result)
    assert "0 of 9 observed item(s) match; showing 0." in text
    assert "does not prove the item does not exist" in text


@pytest.mark.parametrize(
    "kwargs",
    [
        {},  # neither query nor type
        {"query": "a", "limit": 0},
        {"query": "a", "limit": 201},
        {"kinds": ("nope",)},
        {"kinds": ("file", "file")},
        {"kinds": ("module", "file", "other", "module")},
    ],
)
def test_invalid_search_requests_are_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        run(**kwargs)


def test_empty_tree_is_an_unknown_empty_state() -> None:
    result = search_content(tree(), query="x")
    assert result.matches == () and result.observed_node_count == 0
    assert result.completeness == "unknown"


def test_json_envelope_is_versioned_and_never_echoes_the_query() -> None:
    payload = content_search_json(run(query=validate_search_text("READING")))
    assert payload["schema_version"] == 1 and payload["kind"] == "content_search"
    assert payload["filters"] == {"query_applied": True, "kinds": []}
    assert "query" not in payload and "query" not in payload["filters"]  # type: ignore[operator]
    assert set(payload["results"][0]) == {  # type: ignore[index]
        "id",
        "category",
        "provider_type",
        "title",
        "depth",
        "path",
        "parent_module_id",
    }
    assert payload["completeness"] == "unknown" and "proves an item does not exist" in str(
        payload["note"]
    )


def test_hostile_titles_are_sanitized_in_text_and_json() -> None:
    hostile = tree(
        module(
            "1",
            "Mod\x1b]0;x\x07 https://evil.test/a?t=1",
            None,
            topic("2", "Re\x1b[31mading\u202e", "1", "Ty\x1b[0mpe"),
        )
    )
    result = search_content(hostile, query=validate_search_text("reading"))
    blob = render_content_search_text(result) + json.dumps(content_search_json(result))
    for bad in ("\x1b", "\x07", "evil.test", "t=1"):
        assert bad not in blob
    assert "\\u202e" not in blob and "\u202e" not in blob


def test_search_is_iterative_and_handles_maximum_depth_and_width() -> None:
    node: ContentNode = topic("999", "needle", "10")
    for level in range(10, 0, -1):
        node = module(str(level), f"L{level}", None if level == 1 else str(level - 1), node)
    deep = tree(node)
    assert ids(search_content(deep, query="needle")) == ["999"]
    wide = tree(
        module("1", "M", None, *(topic(str(100 + n), f"item {n}", "1") for n in range(2000)))
    )
    result = search_content(wide, query="item", limit=200)
    assert result.matched_count == 2000 and len(result.matches) == 200


# --------------------------------------------------------------------------- CLI


class FakeContent:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def tree(self, course_id: str) -> ContentTree:
        self.calls.append(course_id)
        return SAMPLE


class Auth:
    def header_provider(self) -> dict[str, str]:
        return {}


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> FakeContent:
    fake = FakeContent()
    monkeypatch.setattr(cli, "_load_cli_config", lambda: object())
    monkeypatch.setattr(cli, "_build_auth_service", lambda _: Auth())
    monkeypatch.setattr(cli, "_build_content_service", lambda *_: fake)
    return fake


def test_cli_text_and_json(wired: FakeContent) -> None:
    text = runner.invoke(cli.app, ["content", "search", "--course", "101", "--query", "reading"])
    assert text.exit_code == 0
    assert text.stdout.splitlines()[0].startswith("4 of 9 observed item(s) match; showing 4.")
    assert "10\tfile\tWeek 1: Reading > Reading list.pdf" in text.stdout
    assert "completeness is unknown" in text.stderr
    as_json = runner.invoke(
        cli.app,
        ["content", "search", "--course", "101", "--type", "file", "--type", "other", "--json"],
    )
    payload = json.loads(as_json.stdout)
    assert [r["id"] for r in payload["results"]] == ["10", "11", "12", "13", "14"]
    assert wired.calls == ["101", "101"]  # exactly one tree read per invocation


@pytest.mark.parametrize(
    "args",
    [
        ["--course", "abc", "--query", "x"],
        ["--course", "101"],  # neither query nor type
        ["--course", "101", "--query", ""],
        ["--course", "101", "--query", "x" * 101],
        ["--course", "101", "--query", "a\x1b[31m"],
        ["--course", "101", "--query", "x", "--type", "pdf"],
        ["--course", "101", "--query", "x", "--type", "file", "--type", "file"],
        ["--course", "101", "--query", "x", "--limit", "0"],
        ["--course", "101", "--query", "x", "--limit", "201"],
    ],
)
def test_invalid_requests_exit_2_before_credentials_or_network(
    monkeypatch: pytest.MonkeyPatch, wired: FakeContent, args: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("credentials must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    result = runner.invoke(cli.app, ["content", "search", *args])
    assert result.exit_code == 2 and result.stdout == "" and "error:" in result.stderr
    assert "x" * 101 not in result.stderr and "\x1b" not in result.stderr
    assert wired.calls == []


def test_provider_failure_is_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, wired: FakeContent
) -> None:
    from d2l_cli.client.errors import ProviderEndpointChangedError

    def boom(_: str) -> ContentTree:
        raise ProviderEndpointChangedError("Content structure is unsupported (TOC_SHAPE)")

    monkeypatch.setattr(wired, "tree", boom)
    result = runner.invoke(cli.app, ["content", "search", "--course", "101", "--query", "x"])
    assert result.exit_code == 1 and result.stdout == "" and "TOC_SHAPE" in result.stderr


def test_search_never_requests_files_or_other_routes() -> None:
    """The command only needs the content service's tree(); it has no download surface."""
    from d2l_cli.content_service import ContentService

    assert not hasattr(ContentService, "download") and not hasattr(ContentService, "fetch")
