"""Provider-independent safety helpers for a future attachment download.

**Nothing in the CLI calls this module.** It exists so the destination, name,
size, type and origin rules of docs/ATTACHMENT_DOWNLOAD_DESIGN.md are written
and tested once, with local doubles, before any provider route is verified.
No Brightspace route, field or link is assumed or requested here, and enabling
an attachment command still needs verified provider evidence and owner approval.

Every failure is an ``AttachmentError`` carrying a fixed code; paths, URLs,
titles and bytes are never placed in an error.
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote, urlsplit

from d2l_cli.agent_skill import _check_portable_name

MAX_FILENAME_STEM = 80
_STEM_EXTRA = frozenset(" ._-()")
_EXTENSION_RE = re.compile(r"[a-z0-9]{1,8}")
_MEDIA_TYPE_RE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,63}/[a-z0-9][a-z0-9!#$&^_.+-]{0,63}")
_RESERVED_DEVICE = re.compile(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?")
_IO_REPARSE_TAGS = (0xA0000003, 0xA000000C)  # mount point (junction), symlink


class AttachmentError(Exception):
    """A fixed, non-sensitive failure code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def safe_attachment_filename(
    title: str, *, extension: str, allowed_extensions: frozenset[str], default_stem: str = "file"
) -> str:
    """A local file name derived from display text; never a provider-supplied path.

    Keeps Unicode letters, digits and combining marks (so non-English course
    material stays readable), plus space, dot, dash, underscore and parentheses.
    Everything else (separators, controls, bidi and other format characters,
    symbols) is dropped. The extension must be on the caller's allowlist and is
    never taken from ``title``.
    """
    ext = extension.lower().lstrip(".")
    if not _EXTENSION_RE.fullmatch(ext) or ext not in allowed_extensions:
        raise AttachmentError("extension_not_allowed")
    normalized = unicodedata.normalize("NFC", title)
    kept = "".join(
        ch
        for ch in normalized
        if ch in _STEM_EXTRA or unicodedata.category(ch)[0] in {"L", "N", "M"}
    )
    stem = " ".join(kept.split()).strip(" .-_")[:MAX_FILENAME_STEM].strip(" .-_")
    if not stem:
        stem = default_stem
    if _RESERVED_DEVICE.fullmatch(stem) or _RESERVED_STEM.fullmatch(stem):
        stem = f"{default_stem}-{stem}"
    name = f"{stem}.{ext}"
    try:
        _check_portable_name(name)
    except ValueError:
        raise AttachmentError("name_not_portable") from None
    return name


def validate_content_length(header: str | None, *, max_bytes: int) -> int | None:
    """The advertised length, ``None`` when absent, or an ``AttachmentError``.

    A missing length is allowed because the stream bound still applies; a
    malformed, repeated, signed, non-ASCII-digit or oversized one is not.
    """
    if header is None:
        return None
    if not header.isascii() or not header.isdecimal() or len(header) > 12:
        raise AttachmentError("invalid_content_length")
    length = int(header)
    if length > max_bytes:
        raise AttachmentError("too_large")
    return length


def check_media_type(declared: str | None, allowed: frozenset[str]) -> str:
    """The bare lower-case media type if (and only if) it is allowlisted."""
    if declared is None or any(ch in declared for ch in "\r\n\x00"):
        raise AttachmentError("unsupported_media_type")
    bare = declared.split(";", 1)[0].strip().lower()
    if not _MEDIA_TYPE_RE.fullmatch(bare) or bare not in allowed:
        raise AttachmentError("unsupported_media_type")
    return bare


def relative_same_origin_path(url: str, *, origin: str) -> str:
    """The ``/path?query`` of ``url`` if it stays on ``origin``; otherwise an error.

    Accepts an absolute-path reference (``/a/b``) or an absolute ``https`` URL on
    exactly the origin's scheme, host and port. Rejects userinfo, other hosts or
    ports, protocol-relative ``//host``, backslashes, controls, whitespace,
    fragments, non-ASCII hosts and any dot-segment (including percent-encoded).
    The result is data for a caller that has already decided to request it; this
    function performs no request.
    """
    if (
        not url
        or url.startswith("//")  # protocol-relative; "///host" is read as host by browsers
        or len(url) > 2000
        or any(ch.isspace() or unicodedata.category(ch) == "Cc" or ch == "\\" for ch in url)
    ):
        raise AttachmentError("cross_origin")
    base = urlsplit(origin)
    if base.scheme != "https" or not base.hostname:
        raise AttachmentError("cross_origin")
    parts = urlsplit(url)
    if parts.fragment or parts.username is not None or parts.password is not None:
        raise AttachmentError("cross_origin")
    if parts.scheme or parts.netloc:
        host = parts.hostname or ""
        try:
            port = parts.port or 443
        except ValueError:
            raise AttachmentError("cross_origin") from None
        if (
            parts.scheme != "https"
            or not host.isascii()
            or host.lower() != base.hostname.lower()
            or port != (base.port or 443)
        ):
            raise AttachmentError("cross_origin")
    path = parts.path
    if not path.startswith("/") or path.startswith("//"):
        raise AttachmentError("cross_origin")
    if not path.isascii() or "%u" in path.lower():  # IIS-style %uXXXX and raw Unicode dots
        raise AttachmentError("cross_origin")
    once = unquote(path)
    decoded = unquote(once)  # a doubly-encoded dot segment must not slip through
    if (
        "�" in decoded  # overlong or invalid UTF-8 (for example ..%c0%af)
        or any(unicodedata.category(ch) == "Cc" for ch in decoded)  # encoded NUL, CR, LF
        or re.search(r"%[0-9a-fA-F]{2}", decoded)  # a third layer of encoding
    ):
        raise AttachmentError("cross_origin")
    for segment in re.split(r"[/\\]", decoded):
        # Servlet-style path parameters: "..;/" is a traversal segment on some servers.
        if segment.split(";", 1)[0].strip() in {".", ".."}:
            raise AttachmentError("cross_origin")
    return path + (f"?{parts.query}" if parts.query else "")


def _is_link(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if getattr(info, "st_file_attributes", 0) & reparse:
        return getattr(info, "st_reparse_tag", 0) in _IO_REPARSE_TAGS
    return False


MAX_FILENAME_CHARS = 100
_RESERVED_STEM = re.compile(r"(?i)(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])")


def _check_filename_extras(filename: str) -> None:
    """Rules beyond ``_check_portable_name`` for names a caller passes in directly.

    Bidi and other format characters (spoofing), controls, over-long names, and reserved Windows
    device names even with trailing spaces or dots before the extension or with the superscript
    digits Windows 11 also reserves.
    """
    if len(filename) > MAX_FILENAME_CHARS:
        raise AttachmentError("name_not_portable")
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Zl", "Zp"} for ch in filename):
        raise AttachmentError("name_not_portable")
    stem = filename.split(".", 1)[0].rstrip(" .")
    if _RESERVED_STEM.fullmatch(stem):
        raise AttachmentError("name_not_portable")


def write_stream_exclusively(
    chunks: Iterable[bytes],
    directory: Path,
    filename: str,
    *,
    max_bytes: int,
    expected_length: int | None = None,
) -> Path:
    """Stream ``chunks`` into a new file in ``directory``; never overwrite, never partial.

    ``directory`` must already exist and not be a symlink or junction;
    ``filename`` must be the output of ``safe_attachment_filename``-style
    generation (a bare, portable name). The bytes go to a private temporary file
    in the same directory, are bounded while streaming, checked against the
    advertised length, flushed and ``fsync``ed, then hard-linked to the final
    name (which fails if the name exists, including a dangling symlink created
    after validation). The temporary file is removed on every path.
    """
    if max_bytes < 1 or (expected_length is not None and not 0 <= expected_length <= max_bytes):
        raise AttachmentError("invalid_bound")
    if (
        not filename
        or Path(filename).name != filename
        or any(sep in filename for sep in "/\\")
        or filename.startswith(".")
    ):
        raise AttachmentError("name_not_portable")
    try:
        _check_portable_name(filename)
    except ValueError:
        raise AttachmentError("name_not_portable") from None
    _check_filename_extras(filename)
    if _is_link(directory):
        raise AttachmentError("directory_is_link")
    try:
        resolved = directory.resolve(strict=True)
    except (OSError, RuntimeError):
        raise AttachmentError("directory_missing") from None
    if not resolved.is_dir():
        raise AttachmentError("directory_missing")
    target = resolved / filename
    if os.path.lexists(target):
        raise AttachmentError("destination_exists")
    try:
        descriptor, temporary = tempfile.mkstemp(
            prefix=".d2l-download-", suffix=".tmp", dir=resolved
        )
    except OSError:
        raise AttachmentError("directory_not_writable") from None
    iterator = iter(chunks)
    try:
        written = 0
        with os.fdopen(descriptor, "wb") as output:
            # Errors raised while *iterating* (the caller's transport) propagate untouched;
            # only local write/flush/fsync failures are reported as write_failed.
            for chunk in iterator:
                if not isinstance(chunk, (bytes, bytearray)):
                    raise AttachmentError("invalid_stream")
                written += len(chunk)
                if written > max_bytes:
                    raise AttachmentError("too_large")
                try:
                    output.write(chunk)
                except OSError:
                    raise AttachmentError("write_failed") from None
            try:
                output.flush()
                os.fsync(output.fileno())
            except OSError:
                raise AttachmentError("write_failed") from None
        if written == 0:
            raise AttachmentError("empty")
        if expected_length is not None and written != expected_length:
            raise AttachmentError("length_mismatch")
        try:
            os.link(temporary, target)
        except FileExistsError:
            raise AttachmentError("destination_exists") from None
        except OSError:
            raise AttachmentError("publish_failed") from None
    finally:
        close = getattr(iterator, "close", None)
        if callable(close):
            close()
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return target
