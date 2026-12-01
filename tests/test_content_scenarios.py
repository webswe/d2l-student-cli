"""Complex-hierarchy scenarios for content tree and search (fictional data, no provider)."""

from __future__ import annotations

import pytest

from d2l_cli.content_search import render_content_search_text, search_content
from d2l_cli.content_view import MAX_LINES_CEILING, render_tree_text
from d2l_cli.models.content import ContentNode, ContentTree
from d2l_cli.text_search import validate_search_text


def mod(node_id: int, title: str, children: tuple[ContentNode, ...] = ()) -> ContentNode:
    return ContentNode(str(node_id), title, None, "module", children)


def topic(node_id: int, title: str, kind: str = "File") -> ContentNode:
    return ContentNode(str(node_id), title, None, kind)


def deep_tree() -> ContentTree:
    """Ten nested modules, a same-named topic at every level, and two identically named modules."""
    inner = mod(1000, "Level 10", (topic(2000, "Reading"),))
    for level in range(9, 0, -1):
        inner = mod(level * 100, f"Level {level}", (topic(level, "Reading"), inner))
    return ContentTree("42", (inner, mod(7, "Empty"), mod(8, "Empty")), 25)


def test_duplicate_titles_stay_distinguishable_by_id_and_provider_order() -> None:
    text = render_tree_text(deep_tree())
    lines = [line.strip() for line in text.splitlines()]
    reading = [line for line in lines if line.startswith("Reading")]
    # The tenth topic sits at depth 11, past the hard depth ceiling, and is reported as hidden.
    assert len(reading) == 9 and len(set(reading)) == 9  # each carries its own id
    assert "Depth limit 10 hid 1 item(s)" in text
    assert [line for line in lines if line.startswith("Empty")] == [
        "Empty [module 7]",
        "Empty [module 8]",
    ]
    # Provider order: a module's topic comes before its sub-module.
    assert lines.index("Reading [file 1]") < lines.index("Level 2 [module 200]")


def test_empty_modules_are_marked_not_dropped() -> None:
    text = render_tree_text(deep_tree())
    assert text.count("(empty module)") == 2


def test_depth_limit_counts_what_it_hides_and_says_so() -> None:
    text = render_tree_text(deep_tree(), max_depth=3)
    assert "item(s) below the depth limit" in text
    assert "Depth limit 3 hid" in text and "Level 4" not in text


def test_line_limit_is_exact_and_reports_the_remainder() -> None:
    tree = deep_tree()
    text = render_tree_text(tree, max_lines=5)
    body = [ln for ln in text.splitlines() if "[" in ln and "]" in ln]
    assert len(body) == 5
    assert "more item(s) not shown (--max-lines 5)" in text and "--json" in text


def test_a_tree_at_the_parser_ceiling_renders_within_the_line_cap() -> None:
    wide = ContentTree(
        "1", tuple(mod(i, f"M{i}", (topic(100_000 + i, f"T{i}"),)) for i in range(2500)), 5000
    )
    text = render_tree_text(wide, max_lines=MAX_LINES_CEILING)
    assert len(text.splitlines()) <= MAX_LINES_CEILING + 6  # header, notices and footer only


def test_hostile_titles_cannot_inject_terminal_controls_or_urls() -> None:
    hostile = ContentTree(
        "42",
        (
            mod(1, "A\x1b[31mred\x1b[0m \u202eevil", (topic(2, "https://evil.example/x?t=s3cr3t"),)),
            mod(3, "   "),
        ),
        3,
    )
    text = render_tree_text(hostile)
    assert "\x1b" not in text and "\u202e" not in text
    assert "evil.example" not in text and "s3cr3t" not in text
    assert "(untitled)" in text and "[URL omitted]" in text


def test_an_empty_tree_is_not_reported_as_proof_of_no_content() -> None:
    text = render_tree_text(ContentTree("42", (), 0))
    assert "not proof that the course has no content" in text and "completeness unknown" in text


def search(tree: ContentTree, query: str | None, **kwargs: object) -> list[str]:
    folded = validate_search_text(query) if query is not None else None
    result = search_content(tree, query=folded, **kwargs)  # type: ignore[arg-type]
    return [m.node_id for m in result.matches]


def test_search_returns_every_duplicate_with_its_module_context() -> None:
    tree = deep_tree()
    result = search_content(tree, query=validate_search_text("reading"))
    assert result.matched_count == 10
    assert result.matches[0].path == ("Level 1",)
    assert result.matches[-1].path[:2] == ("Level 1", "Level 2") and result.matches[-1].depth == 11
    text = render_content_search_text(result)
    assert "Level 1 > Level 2 > Level 3" in text


def test_search_is_case_insensitive_and_whitespace_tolerant_but_not_accent_folding() -> None:
    tree = ContentTree("1", (mod(1, "Café École"), mod(2, "Cafe")), 2)
    assert search(tree, "CAFÉ") == ["1"]
    assert search(tree, "  cafe  ") == ["2"]  # accents are not folded: it is not "Café"
    assert search(tree, "éCOLE") == ["1"]


def test_search_type_filter_nested_modules_and_bounds() -> None:
    tree = deep_tree()
    assert search(tree, None, kinds=("module",), limit=3) == ["100", "200", "300"]
    result = search_content(tree, kinds=("module",), limit=3)
    assert result.matched_count == 12 and len(result.matches) == 3
    assert "more match(es) not shown (--limit 3)" in render_content_search_text(result)
    assert search(tree, "reading", kinds=("module",)) == []


def test_search_with_no_match_does_not_claim_the_item_is_absent() -> None:
    text = render_content_search_text(search_content(deep_tree(), query="nonexistent"))
    assert text.startswith("0 of 25 observed item(s) match")
    assert "does not prove" in text


def test_search_refuses_an_unbounded_listing() -> None:
    with pytest.raises(ValueError):
        search_content(deep_tree())
