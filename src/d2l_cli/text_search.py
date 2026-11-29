"""Local, case-insensitive text matching shared by the offline search and filter options.

Pure functions only: no provider access, no I/O. The query is validated before
any credential or network access, and is never echoed back in output or errors.
"""

from __future__ import annotations

import unicodedata

from d2l_cli.announcement_sanitizer import sanitize_plain_text

SEARCH_TEXT_LIMIT = 100


def normalize_search_text(value: str) -> str:
    """Case-insensitive, Unicode-compatibility-folded form used for matching."""
    flat = sanitize_plain_text(value, preserve_lines=False)
    return unicodedata.normalize("NFKC", flat).casefold()


def validate_search_text(value: str) -> str:
    """Return the normalized query, or raise ``ValueError`` (never echoing it)."""
    if len(value) > SEARCH_TEXT_LIMIT or any(
        unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in value
    ):
        raise ValueError("invalid search text")
    folded = normalize_search_text(value)
    if not folded:
        raise ValueError("invalid search text")
    return folded


def text_matches(query: str | None, *texts: str | None) -> bool:
    """True when ``query`` (already normalized) is a substring of any given text."""
    if query is None:
        return True
    return any(t is not None and query in normalize_search_text(t) for t in texts)
