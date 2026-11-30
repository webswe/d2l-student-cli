"""Source files must not hide characters that change what a reviewer sees.

Bidirectional overrides, zero-width and other invisible format characters, and control characters
can make code or a test string read differently from how it executes. Provider-hostile text in tests
is built with explicit escapes (for example ``\\u202e``) so the source itself stays plain.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_WHITESPACE = {"\t", "\n", "\r", "\f"}
FORBIDDEN_CATEGORIES = {"Cf", "Cc", "Zl", "Zp"}  # format, control, line and paragraph separators


def hidden_characters(text: str) -> list[str]:
    return [
        f"U+{ord(c):04X}"
        for c in text
        if c not in ALLOWED_WHITESPACE and unicodedata.category(c) in FORBIDDEN_CATEGORIES
    ]


def test_the_checker_flags_bidi_zero_width_and_control_characters() -> None:
    text = "a" + chr(0x202E) + "b" + chr(0x200B) + "c" + chr(0x2066) + "d" + chr(0x07) + "e"
    assert hidden_characters(text) == ["U+202E", "U+200B", "U+2066", "U+0007"]
    assert hidden_characters("plain ascii, tabs\tand newlines\n and café 课") == []


def test_python_sources_contain_no_hidden_characters() -> None:
    offenders = {}
    for folder in ("src", "tests", "scripts"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            found = hidden_characters(path.read_text(encoding="utf-8"))
            if found:
                offenders[str(path.relative_to(ROOT))] = sorted(set(found))
    assert offenders == {}, "use explicit escapes instead of literal invisible characters"
