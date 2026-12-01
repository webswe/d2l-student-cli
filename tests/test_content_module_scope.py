"""`content tree --module` and `content search --module`: exact, local, fail-closed scoping."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from d2l_cli import cli
from d2l_cli.content_search import content_search_json, render_content_search_text, search_content
from d2l_cli.content_view import (
    ModuleScopeError,
    find_module,
    render_tree_text,
    scope_line,
    scoped_tree,
)
from d2l_cli.models.content import ContentNode, ContentTree
from d2l_cli.text_search import validate_search_text

runner = CliRunner()
RLO = chr(0x202E)  # right-to-left override, built without a literal bidi character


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
        "Week 1",
        None,
        topic("10", "Reading", "1"),
        module(
            "2",
            "Lectures",
            "1",
            topic("11", "Reading", "2"),  # same title as topic 10, different module
            module("3", "Slides", "2", topic("12", "Reading slides", "3", "Link")),
        ),
    ),
    module("4", "Week 2", None, topic("13", "Reading", "4")),
)


# ---------------------------------------------------------------- find_module


def test_find_module_returns_ancestry_by_exact_id() -> None:
    scope = find_module(SAMPLE, "3")
    assert scope.node.title == "Slides"
    assert scope.ancestor_ids == ("1", "2")
    assert scope.ancestor_titles == ("Week 1", "Lectures")
    assert scope.subtree_node_count == 2
    assert scope_line(scope) == "Scope: module 3 located at Week 1 > Lectures."
    assert scope_line(find_module(SAMPLE, "1")) == "Scope: module 1 located at (top level)."


@pytest.mark.parametrize("bad", ["999", "0", ""])
def test_unknown_module_fails_safely(bad: str) -> None:
    with pytest.raises(ModuleScopeError, match="not found"):
        find_module(SAMPLE, bad)


def test_a_topic_id_is_not_a_module() -> None:
    with pytest.raises(ModuleScopeError, match="topic, not a module"):
        find_module(SAMPLE, "10")


def test_duplicate_module_ids_are_refused_not_guessed() -> None:
    duplicated = tree(module("7", "Alpha", None), module("7", "Beta", None))
    with pytest.raises(ModuleScopeError, match="not unique"):
        find_module(duplicated, "7")


def test_module_names_are_never_used_to_resolve() -> None:
    with pytest.raises(ModuleScopeError):
        find_module(SAMPLE, "Lectures")


def test_scope_error_messages_do_not_echo_hostile_text() -> None:
    with pytest.raises(ModuleScopeError) as exc:
        find_module(SAMPLE, f"x{RLO}\x1b[31m https://evil.example/")
    assert RLO not in str(exc.value) and "\x1b" not in str(exc.value)
    assert "evil.example" not in str(exc.value)


def test_empty_tree_has_no_modules_to_scope() -> None:
    with pytest.raises(ModuleScopeError, match="not found"):
        find_module(ContentTree("101", (), 0), "1")


# ---------------------------------------------------------------- tree rendering


def test_scoped_tree_shows_only_the_module_and_its_descendants() -> None:
    scoped = scoped_tree(SAMPLE, find_module(SAMPLE, "2"))
    text = render_tree_text(scoped)
    assert "observed 2 module(s) and 2 topic(s)" in text
    assert "Lectures [module 2]" in text and "Reading slides" in text
    assert "Week 2" not in text and "Week 1" not in text
    assert scoped.completeness == SAMPLE.completeness


def test_depth_limit_is_relative_to_the_scoped_module_and_still_applies() -> None:
    scoped = scoped_tree(SAMPLE, find_module(SAMPLE, "1"))
    text = render_tree_text(scoped, max_depth=1)
    assert "below the depth limit" in text and "Depth limit 1 hid" in text


def test_empty_module_is_labeled() -> None:
    empty = tree(module("5", "Nothing yet", None))
    assert "(empty module)" in render_tree_text(scoped_tree(empty, find_module(empty, "5")))


def test_hostile_titles_in_scope_are_sanitized() -> None:
    hostile = tree(module("9", f"Evil{RLO}\x1b[31m https://evil.example/x", None))
    text = scope_line(find_module(hostile, "9")) + render_tree_text(
        scoped_tree(hostile, find_module(hostile, "9"))
    )
    assert RLO not in text and "\x1b" not in text and "evil.example" not in text


# ---------------------------------------------------------------- search scoping


def ids(result):  # type: ignore[no-untyped-def]
    return [m.node_id for m in result.matches]


def test_search_inside_a_module_excludes_other_modules_and_the_module_itself() -> None:
    q = validate_search_text("reading")
    assert ids(search_content(SAMPLE, query=q)) == ["10", "11", "12", "13"]  # unscoped unchanged
    scoped = search_content(SAMPLE, query=q, module_id="2")
    assert ids(scoped) == ["11", "12"]
    assert scoped.scope_module_id == "2" and scoped.scoped_node_count == 3
    assert scoped.observed_node_count == SAMPLE.node_count  # whole-tree count is preserved


def test_scoped_results_keep_the_full_ancestor_path_and_absolute_depth() -> None:
    match = search_content(SAMPLE, query="reading slides", module_id="2").matches[0]
    assert match.path == ("Week 1", "Lectures", "Slides") and match.depth == 4


def test_duplicate_titles_are_separated_by_scope() -> None:
    q = validate_search_text("reading")
    in_week_two = search_content(SAMPLE, query=q, module_id="4")
    assert ids(in_week_two) == ["13"]
    assert in_week_two.matches[0].parent_module_id == "4"


def test_module_alone_lists_descendants_in_provider_order_with_type_filter() -> None:
    assert ids(search_content(SAMPLE, module_id="1")) == ["10", "2", "11", "3", "12"]
    assert ids(search_content(SAMPLE, module_id="1", kinds=("module",))) == ["2", "3"]
    assert ids(search_content(SAMPLE, module_id="1", kinds=("other",))) == ["12"]


def test_scoped_search_with_unknown_or_topic_module_fails_closed() -> None:
    with pytest.raises(ModuleScopeError):
        search_content(SAMPLE, query="reading", module_id="404")
    with pytest.raises(ModuleScopeError):
        search_content(SAMPLE, query="reading", module_id="10")


def test_scoped_no_match_is_still_unknown_not_absent() -> None:
    result = search_content(SAMPLE, query="zzz", module_id="2")
    text = render_content_search_text(result)
    assert "0 of 8 observed item(s) match; showing 0." in text
    assert "only the 3 item(s) inside module 2 were searched" in text
    assert "does not prove the item does not exist" in text


def test_scope_does_not_change_unscoped_json_shape() -> None:
    unscoped = content_search_json(search_content(SAMPLE, query="reading"))
    assert unscoped["filters"] == {"query_applied": True, "kinds": []}
    scoped = content_search_json(search_content(SAMPLE, query="reading", module_id="2"))
    assert scoped["filters"] == {
        "query_applied": True,
        "kinds": [],
        "module_id": "2",
        "scoped_descendant_count": 3,
    }


def test_large_tree_scoping_is_bounded() -> None:
    leaves = tuple(topic(str(1000 + n), f"Topic {n}", "1") for n in range(5000))
    big = tree(module("1", "Big", None, *leaves), module("2", "Other", None))
    result = search_content(big, query="topic", module_id="1", limit=200)
    assert result.matched_count == 5000 and len(result.matches) == 200
    assert search_content(big, module_id="2").matched_count == 0


# ---------------------------------------------------------------- CLI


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


def invoke(*args: str):  # type: ignore[no-untyped-def]
    return runner.invoke(cli.app, list(args))


def test_default_tree_output_and_json_are_unchanged(wired: FakeContent) -> None:
    payload = json.loads(invoke("content", "tree", "--course", "101", "--json").stdout)
    assert set(payload["content_tree"]) == {"course_id", "completeness", "node_count", "modules"}
    assert len(payload["content_tree"]["modules"]) == 2


def test_tree_module_text_and_json(wired: FakeContent) -> None:
    text = invoke("content", "tree", "--course", "101", "--module", "3")
    assert text.exit_code == 0
    assert text.stdout.startswith("Scope: module 3 located at Week 1 > Lectures.")
    assert "Slides [module 3]" in text.stdout and "Week 2" not in text.stdout
    assert "completeness is unknown" in text.stderr
    payload = json.loads(
        invoke("content", "tree", "--course", "101", "--module", "3", "--json").stdout
    )["content_tree"]
    assert payload["scope"] == {
        "module_id": "3",
        "ancestors": [{"id": "1", "title": "Week 1"}, {"id": "2", "title": "Lectures"}],
    }
    assert payload["node_count"] == 2 and [m["id"] for m in payload["modules"]] == ["3"]


def test_toc_alias_supports_module(wired: FakeContent) -> None:
    assert invoke("content", "toc", "--course", "101", "--module", "4").exit_code == 0


@pytest.mark.parametrize("bad", ["999", "10"])
def test_unknown_or_topic_module_exit_one_after_a_single_read(
    wired: FakeContent, bad: str
) -> None:
    result = invoke("content", "tree", "--course", "101", "--module", bad)
    assert result.exit_code == 1
    assert "error:" in result.stderr and result.stdout == ""
    assert wired.calls == ["101"]


def test_json_failure_is_machine_readable_and_stdout_pure(wired: FakeContent) -> None:
    result = invoke("content", "tree", "--course", "101", "--module", "999", "--json")
    assert result.exit_code == 1
    assert result.stdout.strip() == "" or json.loads(result.stdout)


def test_search_module_cli_text_and_json(wired: FakeContent) -> None:
    text = invoke("content", "search", "--course", "101", "--query", "reading", "--module", "2")
    assert text.exit_code == 0
    assert text.stdout.splitlines()[0].startswith("2 of 8 observed item(s) match; showing 2.")
    assert "11\tfile\tWeek 1 > Lectures > Reading" in text.stdout
    payload = json.loads(
        invoke(
            "content", "search", "--course", "101", "--module", "1", "--type", "module", "--json"
        ).stdout
    )
    assert [r["id"] for r in payload["results"]] == ["2", "3"]
    assert payload["filters"]["module_id"] == "1"


def test_search_module_failure_after_one_read(wired: FakeContent) -> None:
    result = invoke("content", "search", "--course", "101", "--query", "x", "--module", "404")
    assert result.exit_code == 1 and wired.calls == ["101"]


@pytest.mark.parametrize(
    "args",
    [
        ["content", "tree", "--course", "101", "--module", "abc"],
        ["content", "tree", "--course", "101", "--module", "1.5"],
        ["content", "tree", "--course", "101", "--module", ""],
        ["content", "search", "--course", "101", "--query", "x", "--module", "Week 1"],
        ["content", "search", "--course", "101", "--module", "-1"],
    ],
)
def test_malformed_module_is_rejected_before_credentials(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("credentials or config must not be touched")

    monkeypatch.setattr(cli, "_load_cli_config", forbidden)
    assert invoke(*args).exit_code == 2


def test_scoping_adds_no_provider_requests(wired: FakeContent) -> None:
    invoke("content", "tree", "--course", "101")
    invoke("content", "tree", "--course", "101", "--module", "2", "--max-depth", "1")
    invoke("content", "search", "--course", "101", "--query", "r", "--module", "2")
    assert wired.calls == ["101", "101", "101"]  # exactly one tree read per command


def test_search_without_any_selector_is_still_refused(wired: FakeContent) -> None:
    result = invoke("content", "search", "--course", "101")
    assert result.exit_code == 2 and wired.calls == []
