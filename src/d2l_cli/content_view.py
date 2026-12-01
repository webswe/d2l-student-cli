"""Pure presentation of an already-read course content tree.

No provider access and no I/O. The tree comes from the existing single table-of-
contents read; this module only decides how to show it. Nothing here follows,
resolves or exposes a provider URL, and provider titles are untrusted text.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from d2l_cli.announcement_sanitizer import sanitize_plain_text
from d2l_cli.markdown_report import omit_urls
from d2l_cli.models.content import ContentNode, ContentTree

TITLE_LIMIT = 200
LABEL_LIMIT = 40
DEFAULT_MAX_LINES = 500
MAX_LINES_CEILING = 5_000
MAX_DEPTH_CEILING = 10  # the parser never returns a deeper tree

KINDS = ("module", "file", "other")


def safe_text(value: str, limit: int = TITLE_LIMIT) -> str:
    """Single-line, control-free, URL-free, bounded text for terminal output."""
    flat = omit_urls(sanitize_plain_text(value, preserve_lines=False))
    if not flat:
        return "(untitled)"
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def kind_category(node: ContentNode) -> str:
    """``module``, ``file`` (the only topic type the CLI understands) or ``other``."""
    if node.kind == "module":
        return "module"
    return "file" if node.kind.strip().casefold() == "file" else "other"


def kind_label(node: ContentNode) -> str:
    """A short, honest label: unknown topic types keep the provider's own identifier."""
    category = kind_category(node)
    if category != "other":
        return category
    identifier = safe_text(node.kind, LABEL_LIMIT)
    return f"other: {identifier}" if identifier != "(untitled)" else "other"


@dataclass(frozen=True, slots=True)
class TreeCounts:
    modules: int
    topics: int
    deepest: int


def count_tree(tree: ContentTree) -> TreeCounts:
    modules = topics = deepest = 0
    stack = [(node, 1) for node in reversed(tree.modules)]
    while stack:  # iterative: bounded by the parser's node limit, never by recursion depth
        node, depth = stack.pop()
        deepest = max(deepest, depth)
        if node.kind == "module":
            modules += 1
        else:
            topics += 1
        stack.extend((child, depth + 1) for child in reversed(node.children))
    return TreeCounts(modules, topics, deepest)


def walk(tree: ContentTree) -> Iterator[tuple[ContentNode, int, tuple[str, ...]]]:
    """Yield ``(node, depth, ancestor_titles)`` in provider order (topics, then sub-modules)."""
    stack: list[tuple[ContentNode, int, tuple[str, ...]]] = [
        (node, 1, ()) for node in reversed(tree.modules)
    ]
    while stack:
        node, depth, trail = stack.pop()
        yield node, depth, trail
        below = (*trail, node.title)
        stack.extend((child, depth + 1, below) for child in reversed(node.children))


class ModuleScopeError(ValueError):
    """The requested module cannot be used as an exact scope (message is safe to print)."""


@dataclass(frozen=True, slots=True)
class ModuleScope:
    node: ContentNode
    ancestor_ids: tuple[str, ...]
    ancestor_titles: tuple[str, ...]

    @property
    def subtree_node_count(self) -> int:
        return 1 + _subtree_size(self.node)


def find_module(tree: ContentTree, module_id: str) -> ModuleScope:
    """Locate one module by exact id in the already-read tree; never guess.

    Fails closed: an id that is absent, shared by several nodes, or that names a
    topic (not a module) is refused. Nothing is synthesized and nothing is read.
    """
    found: list[ModuleScope] = []
    stack: list[tuple[ContentNode, tuple[str, ...], tuple[str, ...]]] = [
        (n, (), ()) for n in reversed(tree.modules)
    ]
    while stack:
        node, ids, titles = stack.pop()
        if node.id == module_id:
            found.append(ModuleScope(node, ids, titles))
        stack.extend(
            (child, (*ids, node.id), (*titles, node.title)) for child in reversed(node.children)
        )
    if not found:
        raise ModuleScopeError(
            f"module {safe_text(module_id, 20)} was not found in the visible content tree "
            "(the listing can omit restricted items)"
        )
    if len(found) > 1:
        raise ModuleScopeError(
            f"module id {safe_text(module_id, 20)} is not unique in the content tree; "
            "refusing to guess"
        )
    if found[0].node.kind != "module":
        raise ModuleScopeError(
            f"{safe_text(module_id, 20)} is a topic, not a module; pass a module id"
        )
    return found[0]


def scoped_tree(tree: ContentTree, scope: ModuleScope) -> ContentTree:
    """The selected module as a one-root tree (counts cover only that subtree)."""
    return ContentTree(tree.course_id, (scope.node,), scope.subtree_node_count, tree.completeness)


def scope_line(scope: ModuleScope) -> str:
    where = " > ".join(safe_text(t, 80) for t in scope.ancestor_titles) or "(top level)"
    return f"Scope: module {safe_text(scope.node.id, 20)} located at {where}."


def _subtree_size(node: ContentNode) -> int:
    total = 0
    stack = list(node.children)
    while stack:
        current = stack.pop()
        total += 1
        stack.extend(current.children)
    return total


def render_tree_text(
    tree: ContentTree, *, max_depth: int = MAX_DEPTH_CEILING, max_lines: int = DEFAULT_MAX_LINES
) -> str:
    """Indented outline: provider order, bounded depth and lines, explicit unknown states."""
    if not 1 <= max_depth <= MAX_DEPTH_CEILING:
        raise ValueError("max_depth out of range")
    if not 1 <= max_lines <= MAX_LINES_CEILING:
        raise ValueError("max_lines out of range")
    counts = count_tree(tree)
    lines = [
        f"Course {safe_text(tree.course_id, 20)} content: observed {counts.modules} module(s) "
        f"and {counts.topics} topic(s); completeness {safe_text(tree.completeness, 20)}."
    ]
    if not tree.modules:
        lines.append(
            "No visible content was returned. This is not proof that the course has no "
            "content: the listing can omit restricted or unavailable items."
        )
        return "\n".join(lines) + "\n"

    printed = 0
    cut_by_lines = 0
    cut_by_depth = 0

    def emit(text: str) -> bool:
        nonlocal printed
        if printed >= max_lines:
            return False
        lines.append(text)
        printed += 1
        return True

    stack: list[tuple[ContentNode, int]] = [(n, 1) for n in reversed(tree.modules)]
    while stack:
        node, depth = stack.pop()
        indent = "  " * (depth - 1)
        shown = emit(f"{indent}{safe_text(node.title)} [{kind_label(node)} {node.id}]")
        if not shown:
            cut_by_lines += 1 + _subtree_size(node)
            continue
        if node.kind == "module" and not node.children:
            emit(f"{indent}  (empty module)")
        elif node.children and depth >= max_depth:
            cut_by_depth += _subtree_size(node)
            emit(f"{indent}  ... {_subtree_size(node)} item(s) below the depth limit")
        else:
            stack.extend((child, depth + 1) for child in reversed(node.children))
    if cut_by_lines:
        lines.append(
            f"... {cut_by_lines} more item(s) not shown (--max-lines {max_lines}); "
            "use --json for the full tree."
        )
    if cut_by_depth:
        lines.append(f"Depth limit {max_depth} hid {cut_by_depth} item(s) (--max-depth).")
    lines.append(
        "Order is the provider's (topics before sub-modules); titles are untrusted text and "
        "no file was retrieved."
    )
    return "\n".join(lines) + "\n"
