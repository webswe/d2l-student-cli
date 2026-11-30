"""Explicit, exclusive publication of one already-rendered local report.

A report file contains academic records, so this module is deliberately small
and fail-closed. It never overwrites, never follows a symlink or junction at
the destination or its parent directory, never reports paths or contents in
errors, and never leaves a partial file under the final name. The report is
rendered in memory by the caller; nothing here contacts a provider.

Residual limits (documented in docs/REPORT_EXPORT.md): only the destination's
immediate parent and final component are inspected for links, so a link
higher in an absolute path is resolved by the operating system; Windows file
permissions are inherited from the directory ACL rather than set here.
"""

from __future__ import annotations

import os
import stat
import tempfile
import unicodedata
from pathlib import Path

from d2l_cli.agent_skill import _check_portable_name

MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_PATH_CHARS = 240

EXTENSIONS: dict[str, frozenset[str]] = {
    "json": frozenset({".json"}),
    "markdown": frozenset({".md", ".markdown"}),
    "text": frozenset({".txt"}),
}

_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
_IO_REPARSE_TAG_SYMLINK = 0xA000000C


class ExportError(Exception):
    """A fixed, non-sensitive failure code; never a path, record, or OS message."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _is_link(path: Path) -> bool:
    """True for a symlink, or a Windows symlink/junction (reparse) entry."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    if attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        tag = getattr(info, "st_reparse_tag", 0)
        return tag in (_IO_REPARSE_TAG_MOUNT_POINT, _IO_REPARSE_TAG_SYMLINK)
    return False


def validate_destination(raw: Path, *, cwd: Path, report_format: str) -> Path:
    """Return a creatable destination or raise ``ExportError`` with a fixed code."""
    text = str(raw)
    if (
        not raw.name
        or not text
        or len(text) > MAX_PATH_CHARS
        or any(unicodedata.category(ch) in {"Cc", "Cf", "Cs"} for ch in text)
    ):
        raise ExportError("invalid_path")
    if ".." in raw.parts:
        raise ExportError("path_traversal")
    # UNC, device and extended paths, and alternate data streams.
    if text.startswith(("\\\\", "//")) or ":" in text[2:] or (":" in text[:2] and len(text) < 3):
        raise ExportError("unsupported_path")
    if len(text) >= 2 and text[1] == ":" and not text[0].isalpha():
        raise ExportError("unsupported_path")
    target = raw if raw.is_absolute() else cwd / raw
    name = target.name
    if not name or name in {".", ".."}:
        raise ExportError("invalid_path")
    try:
        _check_portable_name(name)
    except ValueError:
        raise ExportError("name_not_portable") from None
    if target.suffix.lower() not in EXTENSIONS.get(report_format, frozenset()):
        raise ExportError("extension_mismatch")
    parent = target.parent
    if _is_link(parent):
        raise ExportError("parent_is_link")
    try:
        resolved_parent = parent.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ExportError("parent_missing") from None
    if not resolved_parent.is_dir():
        raise ExportError("parent_missing")
    destination = resolved_parent / name
    # lexists is true for a dangling symlink, which a plain exists() would miss.
    if os.path.lexists(destination):
        raise ExportError("destination_exists")
    return destination


def encode_report(text: str) -> bytes:
    data = text.encode("utf-8")
    if len(data) > MAX_REPORT_BYTES:
        raise ExportError("report_too_large")
    return data


def publish_report(destination: Path, data: bytes) -> None:
    """Write ``data`` to a private temporary file, then link it into place.

    ``os.link`` fails if the final name exists, including a dangling symlink
    introduced after validation, so an existing path is never replaced and a
    link is never written through.
    """
    if len(data) > MAX_REPORT_BYTES:
        raise ExportError("report_too_large")
    parent = destination.parent
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".d2l-report-", suffix=".tmp", dir=parent
        )
    except OSError:
        raise ExportError("directory_not_writable") from None
    try:
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
        except OSError:
            raise ExportError("write_failed") from None
        try:
            os.link(temporary_name, destination)
        except FileExistsError:
            raise ExportError("destination_exists") from None
        except OSError:
            raise ExportError("publish_failed") from None
    finally:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
