"""Local search over an already-read course content tree.

Pure and offline: it filters the single table-of-contents read the existing
``content tree`` command makes. No provider request, no crawling, no download,
no new route. Results keep provider order and carry the original (unfiltered)
observed counts, so a partial match list is never mistaken for the whole tree.
"""

from __future__ import annotations

from dataclasses import dataclass

from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.content_view import find_module
from d2l_cli.markdown_report import omit_urls
from d2l_cli.models.content import ContentNode, ContentTree
from d2l_cli.text_search import text_matches

SCHEMA_VERSION = 1
SEARCH_KINDS = ("module", "file", "other")
DEFAULT_SEARCH_LIMIT = 50
MAX_SEARCH_LIMIT = 200
FIELD_LIMIT = 200
MAX_KIND_FILTERS = 3


def _clean(value: str, limit: int = FIELD_LIMIT) -> str:
    flat = omit_urls(sanitize_plain_text(value, preserve_lines=False))
    if not flat:
        return ""
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def category(node: ContentNode) -> str:
    """``module``, ``file`` (the only topic type the CLI understands) or ``other``."""
    if node.kind == "module":
        return "module"
    return "file" if node.kind.strip().casefold() == "file" else "other"


@dataclass(frozen=True, slots=True)
class ContentMatch:
    node_id: str
    category: str
    provider_type: str
    title: str
    depth: int
    path: tuple[str, ...]
    parent_module_id: str | None


@dataclass(frozen=True, slots=True)
class ContentSearchResult:
    course_id: str
    completeness: str
    observed_node_count: int
    matched_count: int
    matches: tuple[ContentMatch, ...]
    limit: int
    query_applied: bool
    kinds: tuple[str, ...]
    scope_module_id: str | None = None
    scoped_node_count: int | None = None


def search_content(
    tree: ContentTree,
    *,
    query: str | None = None,
    kinds: tuple[str, ...] = (),
    limit: int = DEFAULT_SEARCH_LIMIT,
    module_id: str | None = None,
) -> ContentSearchResult:
    """Match node *titles* (not ancestor titles) in provider order.

    ``query`` must already be normalized (``text_search.validate_search_text``).
    With neither a query nor a kind filter the call is refused: listing the
    whole tree is ``content tree``'s job, and an unbounded "search" is not a search.
    """
    if not 1 <= limit <= MAX_SEARCH_LIMIT:
        raise ValueError("limit out of range")
    if query is None and not kinds and module_id is None:
        raise ValueError("a query, a kind filter or a module scope is required")
    if (
        len(kinds) > MAX_KIND_FILTERS
        or len(set(kinds)) != len(kinds)
        or any(k not in SEARCH_KINDS for k in kinds)
    ):
        raise ValueError("unsupported kind filter")
    matched = 0
    shown: list[ContentMatch] = []
    scope = find_module(tree, module_id) if module_id is not None else None
    stack: list[tuple[ContentNode, int, tuple[str, ...]]] = [
        (node, 1, ()) for node in reversed(tree.modules)
    ]
    descendants: set[int] | None = None  # node identity, so equal-looking nodes are never merged
    if scope is not None:
        descendants = set()
        walk_stack = list(scope.node.children)
        while walk_stack:
            current = walk_stack.pop()
            descendants.add(id(current))
            walk_stack.extend(current.children)
    while stack:  # iterative, provider order (topics before sub-modules)
        node, depth, trail = stack.pop()
        kind = category(node)
        eligible = descendants is None or id(node) in descendants
        if eligible and (not kinds or kind in kinds) and text_matches(query, node.title):
            matched += 1
            if len(shown) < limit:
                shown.append(
                    ContentMatch(
                        node.id,
                        kind,
                        "module" if kind == "module" else _clean(node.kind, 40) or "unknown",
                        _clean(node.title) or "(untitled)",
                        depth,
                        trail,
                        node.parent_module_id,
                    )
                )
        below = (*trail, _clean(node.title, 80) or "(untitled)")
        stack.extend((child, depth + 1, below) for child in reversed(node.children))
    return ContentSearchResult(
        course_id=tree.course_id,
        completeness=tree.completeness,
        observed_node_count=tree.node_count,
        matched_count=matched,
        matches=tuple(shown),
        limit=limit,
        query_applied=query is not None,
        kinds=kinds,
        scope_module_id=module_id,
        scoped_node_count=(scope.subtree_node_count - 1) if scope else None,
    )


def content_search_json(result: ContentSearchResult) -> dict[str, object]:
    """Versioned envelope (``content_search`` v1). The query text is never echoed."""
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "content_search",
        "course_id": result.course_id,
        "completeness": result.completeness,
        "observed_node_count": result.observed_node_count,
        "matched_count": result.matched_count,
        "returned_count": len(result.matches),
        "limit": result.limit,
        "filters": _filters_json(result),
        "note": (
            "Matches are drawn from one table-of-contents read; completeness is unknown, so "
            "no match list proves an item does not exist."
        ),
        "results": [
            {
                "id": m.node_id,
                "category": m.category,
                "provider_type": m.provider_type,
                "title": m.title,
                "depth": m.depth,
                "path": list(m.path),
                "parent_module_id": m.parent_module_id,
            }
            for m in result.matches
        ],
    }


def _filters_json(result: ContentSearchResult) -> dict[str, object]:
    filters: dict[str, object] = {
        "query_applied": result.query_applied,
        "kinds": list(result.kinds),
    }
    if result.scope_module_id is not None:  # additive; absent unless --module was used
        filters["module_id"] = result.scope_module_id
        filters["scoped_descendant_count"] = result.scoped_node_count
    return filters


def render_content_search_text(result: ContentSearchResult) -> str:
    lines = [
        f"{result.matched_count} of {result.observed_node_count} observed item(s) match; "
        f"showing {len(result.matches)}. Completeness: {_clean(result.completeness, 20)}."
    ]
    if result.scope_module_id is not None:
        lines.append(
            f"Scope: only the {result.scoped_node_count} item(s) inside module "
            f"{_clean(result.scope_module_id, 20)} were searched "
            "(the module itself is not a match)."
        )
    for m in result.matches:
        where = " > ".join(m.path) if m.path else "(top level)"
        lines.append(f"{m.node_id}\t{m.category}\t{where} > {m.title}")
    if result.matched_count > len(result.matches):
        lines.append(
            f"... {result.matched_count - len(result.matches)} more match(es) not shown "
            f"(--limit {result.limit})."
        )
    if not result.matches:
        lines.append(
            "No match. The listing can omit restricted items, so this does not prove the "
            "item does not exist."
        )
    return "\n".join(lines) + "\n"
