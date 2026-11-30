"""Adversarial Markdown tests: provider text must stay inert once a real parser renders it.

Instead of asserting on escape characters, every Markdown report is parsed with a
CommonMark parser (``markdown-it-py``, already present as a dependency of ``rich``) with
raw HTML *enabled*, the worst case for a viewer. Hostile provider text must not add a
block (heading, list item, table, quote, code fence, rule), a link, an image or any HTML:
the block structure of a hostile report must equal that of a benign report of the same shape.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from markdown_it import MarkdownIt
from markdown_it.token import Token
from test_academic_views_cli import build, grade

from d2l_cli.academic_views import (
    announcements_overview_json,
    assignments_dashboard_json,
    grades_overview_json,
    render_view_markdown,
    student_overview_json,
)
from d2l_cli.markdown_report import render_snapshot_markdown
from d2l_cli.models.announcement import Announcement
from d2l_cli.models.assignment import Assignment
from d2l_cli.models.course import Course
from d2l_cli.snapshot_service import Snapshot

PAYLOADS = [
    "# Heading injection",
    "## second\n# third",
    "- bullet\n- list",
    "1. ordered\n2. list",
    "> quote",
    "```\ncode fence\n```",
    "~~~\ntilde fence\n~~~",
    "    indented code",
    "| a | b |\n|---|---|\n| 1 | 2 |",
    "---",
    "***",
    "===",
    "Setext\n======",
    "[click](http://evil.test/x)",
    "[click](javascript:alert(1))",
    "![pixel](http://evil.test/p.png)",
    "[ref]: http://evil.test/ref\n\n[ref]",
    "<http://evil.test/auto>",
    "<mailto:a@evil.test>",
    "http://evil.test/bare",
    "https://evil.test/bare?x=1",
    "www.evil.test/bare",
    "ftp://evil.test/f",
    "javascript:alert(1)",
    "<img src=x onerror=alert(1)>",
    "<script>alert(1)</script>",
    "<iframe src=//evil.test></iframe>",
    "<!-- comment -->",
    "<details open><summary>x</summary></details>",
    "&lt;script&gt;alert(1)&lt;/script&gt;",
    "&#x3c;img src=x&#x3e;",
    "\\<script>",
    "`code` and ``double``",
    "**bold** __bold__ *em* _em_ ~~del~~",
    "line one  \nhard break",
    "\\\nbackslash break",
    "\u202eright-to-left\u202c",
    "\u200bzero\u200dwidth\ufeff",
    "\x1b[31mred\x1b]0;title\x07",
    "tab\there\r\nCRLF",
    "{{template}} ${var} %s %(x)s {0}",
    "$$math$$ \\( x \\)",
    "- [ ] task\n- [x] done",
    "[^1]: footnote\n\n[^1]",
    "*[HTML]: Hyper Text",
    ":emoji: <3 :+1:",
    "a" * 3000,
]


def hostile_course(index: int, text: str) -> Course:
    return Course(
        str(100 + index),
        f"C{index} {text}",
        f"N{index} {text}",
        "Fall",
        True,
        True,
        False,
        None,
        None,
    )


def snapshot_with(text: str, *, rows: int = 2) -> tuple[Snapshot, object]:
    ids = ["100", "101"]
    service, _, reader = build([hostile_course(i, text) for i in range(2)])
    for cid in ids:
        reader.assignments[cid] = tuple(
            Assignment(
                str(n + 1), cid, f"A{n} {text}", f"S {text}", f"{text}", datetime(2026, 5, 4 + n)
            )
            for n in range(rows)
        )
        reader.grades[cid] = tuple(
            grade(cid, f"G{n} {text}", f"g {text}", f"p {text}", f"w {text}") for n in range(rows)
        )
        reader.announcements[cid] = tuple(
            Announcement(cid, str(10 + n), f"T{n} {text}", f"B{n} {text}", f"/d/{text}")
            for n in range(rows)
        )
    return service.get_snapshot(max_courses=2, provider_order=True), reader


def reports(text: str) -> dict[str, str]:
    snap, _ = snapshot_with(text)
    return {
        "snapshot": render_snapshot_markdown(snap),
        "grades": render_view_markdown(grades_overview_json(snap)),
        "assignments": render_view_markdown(assignments_dashboard_json(snap, sort="due")),
        "announcements": render_view_markdown(announcements_overview_json(snap)),
        "student": render_view_markdown(student_overview_json(snap)),
    }


def parser() -> MarkdownIt:
    # html=True is the worst case: raw HTML in the source would be passed through.
    return MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])


def block_shape(markdown: str) -> list[str]:
    """Block-level token types, ignoring inline text (what a reader sees as structure)."""
    return [t.type for t in parser().parse(markdown) if t.type != "inline"]


def inline_types(tokens: list[Token]) -> set[str]:
    kinds: set[str] = set()
    for token in tokens:
        if token.type == "inline":
            kinds.update(child.type for child in token.children or [])
        kinds.add(token.type)
    return kinds


FORBIDDEN = {
    "link_open",
    "image",
    "html_inline",
    "html_block",
    "code_block",
    "fence",
    "blockquote_open",
    "hr",
    "table_open",
    "s_open",
    "strong_open",
    "em_open",
    "code_inline",
}


@pytest.mark.parametrize("text", PAYLOADS, ids=lambda t: repr(t)[:40])
def test_hostile_provider_text_adds_no_structure_link_image_or_html(text: str) -> None:
    benign = reports("plain")
    hostile = reports(text)
    for name, markdown in hostile.items():
        kinds = inline_types(parser().parse(markdown))
        assert not kinds & FORBIDDEN, (name, kinds & FORBIDDEN)
        assert block_shape(markdown) == block_shape(benign[name]), name
        assert "\x1b" not in markdown and "\x07" not in markdown
        assert "\u202e" not in markdown and "\u200b" not in markdown and "\ufeff" not in markdown


def test_baseline_reports_use_only_expected_structure() -> None:
    kinds = {k for md in reports("plain").values() for k in inline_types(parser().parse(md))}
    assert kinds <= {
        "heading_open",
        "heading_close",
        "paragraph_open",
        "paragraph_close",
        "bullet_list_open",
        "bullet_list_close",
        "list_item_open",
        "list_item_close",
        "inline",
        "text",
        "softbreak",
    }


def test_urls_in_provider_text_are_replaced_not_linked() -> None:
    markdown = "\n".join(
        reports("see http://evil.test/a and www.evil.test and https://e.test").values()
    )
    assert "evil.test" not in markdown and "e.test" not in markdown
    assert "URL omitted" in markdown


def test_detail_references_never_reach_a_report() -> None:
    markdown = "\n".join(reports("x").values())
    assert "/d/" not in markdown


def test_email_addresses_are_not_turned_into_active_links_by_commonmark() -> None:
    # Extended-autolink renderers can linkify bare addresses; the escape of '.' and '-' keeps
    # the local part and domain from forming a recognizable address in the source text.
    markdown = "\n".join(reports("write to student@evil.test now").values())
    assert "student@evil.test" not in markdown


def test_the_detector_is_sensitive_to_unescaped_provider_text() -> None:
    """Guard against a vacuous suite: a naive renderer must be flagged by the same checks."""

    def naive(text: str) -> str:
        return f"# Report\n\n{text}\n"

    benign = naive("plain")
    for text in ("# Heading injection", "[click](http://evil.test/x)", "<script>x</script>", "> q"):
        hostile = naive(text)
        flagged = inline_types(parser().parse(hostile)) & FORBIDDEN
        assert flagged or block_shape(hostile) != block_shape(benign), text
