"""Keep ordinary output from crashing on a console or pipe that cannot encode a character.

Provider text (course names, titles) and the report headings can contain characters that a
legacy Windows code page or a redirected pipe cannot represent. Python's default ``strict`` error
handler turns that into an uncaught ``UnicodeEncodeError`` traceback in the middle of a report.
Switching the two output streams to ``replace`` prints ``?`` for the unrepresentable character
instead. Machine output is unaffected: JSON is emitted with ``ensure_ascii`` and is pure ASCII.
"""

from __future__ import annotations

import sys


def harden_output_streams() -> None:
    """Make stdout and stderr substitute unencodable characters instead of raising."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):  # a closed or detached stream: nothing to harden
            continue
