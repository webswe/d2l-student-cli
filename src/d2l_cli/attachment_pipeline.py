"""Provider-independent, offline-only download pipeline (not wired to any command).

**Nothing in the CLI calls this module and it knows no Brightspace route.** It composes the audited
helpers in ``attachment_safety`` and ``docx_guard`` over a caller-supplied byte iterator, so a
future
authenticated command (blocked on route and read-state evidence, see docs/ATTACHMENT_READINESS.md)
only has to supply bytes, a declared media type, a length header and a destination.

Order of operations, chosen so that a failure never leaves a file and never wastes a request:

1. ``precheck_directory`` (before any provider request): the destination directory exists and is
   not a symlink or junction.
2. Declared media type must be allowlisted; the length header must be well formed and within bound.
3. The stream is collected in memory under the bound; a length mismatch is an error.
4. The bytes must really be what the declared type says (signature, DOCX structure, UTF-8 text).
5. Only then is a new file created, exclusively and atomically; an existing name is never replaced.

All failures are ``AttachmentError`` with a fixed code; paths, titles, bytes and provider text are
never placed in an error.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from d2l_cli.attachment_safety import (
    AttachmentError,
    _is_link,
    check_media_type,
    safe_attachment_filename,
    validate_content_length,
    write_stream_exclusively,
)
from d2l_cli.client.errors import D2LError
from d2l_cli.docx_guard import DOCX_MEDIA_TYPE, ZIP_MAGIC, validate_docx

MAX_DOWNLOAD_BYTES = 8 * 1024 * 1024
_CHUNK_LIMIT = 1 << 20  # a single chunk larger than this is refused outright


@dataclass(frozen=True)
class MediaRule:
    extension: str
    validate: Callable[[bytes], None]


def _check_pdf(data: bytes) -> None:
    if not data.startswith(b"%PDF-"):  # a signature check only; not structural PDF validation
        raise AttachmentError("signature_mismatch")


def _check_docx(data: bytes) -> None:
    if not data.startswith(ZIP_MAGIC):
        raise AttachmentError("signature_mismatch")
    try:
        validate_docx(data)
    except D2LError:
        raise AttachmentError("invalid_document") from None


def _check_text(data: bytes) -> None:
    if data.startswith((b"%PDF-", ZIP_MAGIC)) or b"\x00" in data:
        raise AttachmentError("signature_mismatch")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise AttachmentError("invalid_text") from None


DEFAULT_RULES: dict[str, MediaRule] = {
    "application/pdf": MediaRule("pdf", _check_pdf),
    DOCX_MEDIA_TYPE: MediaRule("docx", _check_docx),
    "text/plain": MediaRule("txt", _check_text),
}


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    media_type: str
    size: int


def precheck_directory(directory: Path) -> None:
    """Refuse an unusable destination *before* any provider request is made."""
    if _is_link(directory):
        raise AttachmentError("directory_is_link")
    try:
        ok = directory.resolve(strict=True).is_dir()
    except (OSError, RuntimeError):
        ok = False
    if not ok:
        raise AttachmentError("directory_missing")


def collect_stream(
    chunks: Iterable[bytes], *, max_bytes: int, expected_length: int | None
) -> bytes:
    """Collect at most ``max_bytes``; the iterator is always closed, even on failure."""
    iterator = iter(chunks)
    parts: list[bytes] = []
    total = 0
    try:
        for chunk in iterator:
            if not isinstance(chunk, (bytes, bytearray)) or len(chunk) > _CHUNK_LIMIT:
                raise AttachmentError("invalid_stream")
            total += len(chunk)
            if total > max_bytes:
                raise AttachmentError("too_large")
            parts.append(bytes(chunk))
    finally:
        close = getattr(iterator, "close", None)
        if callable(close):
            close()
    if total == 0:
        raise AttachmentError("empty")
    if expected_length is not None and total != expected_length:
        raise AttachmentError("length_mismatch")
    return b"".join(parts)


def download_to_file(
    chunks: Iterable[bytes],
    *,
    declared_media_type: str | None,
    content_length_header: str | None,
    title: str,
    directory: Path,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    rules: dict[str, MediaRule] | None = None,
) -> DownloadResult:
    """Validate and publish one explicit download as a new local file.

    ``title`` is display text used only to derive a safe local name; it never selects a path, and
    the extension comes from the validated media type. Nothing is written unless every check
    passes, and an existing file is never replaced.
    """
    active = DEFAULT_RULES if rules is None else rules
    if not 1 <= max_bytes <= MAX_DOWNLOAD_BYTES:
        raise AttachmentError("invalid_bound")
    precheck_directory(directory)
    media_type = check_media_type(declared_media_type, frozenset(active))
    expected = validate_content_length(content_length_header, max_bytes=max_bytes)
    data = collect_stream(chunks, max_bytes=max_bytes, expected_length=expected)
    rule = active[media_type]
    rule.validate(data)
    name = safe_attachment_filename(
        title, extension=rule.extension, allowed_extensions=frozenset({rule.extension})
    )
    path = write_stream_exclusively(
        [data], directory, name, max_bytes=max_bytes, expected_length=len(data)
    )
    return DownloadResult(path=path, media_type=media_type, size=len(data))
