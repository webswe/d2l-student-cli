"""Offline attachment-pipeline readiness: fictional byte streams, no provider, no network."""

from __future__ import annotations

import ast
import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from d2l_cli import attachment_pipeline as ap
from d2l_cli import attachment_safety as a
from d2l_cli.docx_guard import DOCX_MEDIA_TYPE
from tests.test_docx_syllabus import docx

SRC = Path(__file__).resolve().parents[1] / "src" / "d2l_cli"
PDF = b"%PDF-1.7\nfictional\n%%EOF"
TEXT = "Fictional syllabus \u2014 caf\u00e9\n".encode()


def stream(*parts: bytes) -> Iterator[bytes]:
    yield from parts


def run(
    directory: Path,
    data: bytes = PDF,
    media: str | None = "application/pdf",
    length: str | None = None,
    title: str = "Course Outline",
    **kwargs: object,
) -> ap.DownloadResult:
    return ap.download_to_file(
        stream(data),
        declared_media_type=media,
        content_length_header=length,
        title=title,
        directory=directory,
        **kwargs,  # type: ignore[arg-type]
    )


def fails(code: str, directory: Path, *args: object, **kwargs: object) -> None:
    before = sorted(os.listdir(directory))
    with pytest.raises(a.AttachmentError) as caught:
        run(directory, *args, **kwargs)  # type: ignore[arg-type]
    assert caught.value.code == code
    assert sorted(os.listdir(directory)) == before, "a failed download must leave nothing behind"


def test_each_allowed_type_is_published_as_a_new_file(tmp_path: Path) -> None:
    pdf = run(tmp_path, PDF, "application/pdf", title="Week 1 Notes")
    text = run(tmp_path, TEXT, "text/plain; charset=utf-8", title="Plain Notes")
    word = run(tmp_path, docx(), DOCX_MEDIA_TYPE, title="Word Notes")
    assert [r.path.name for r in (pdf, text, word)] == [
        "Week 1 Notes.pdf",
        "Plain Notes.txt",
        "Word Notes.docx",
    ]
    assert pdf.path.read_bytes() == PDF and pdf.size == len(PDF)
    assert sorted(os.listdir(tmp_path)) == sorted(r.path.name for r in (pdf, text, word))


def test_existing_files_are_never_replaced(tmp_path: Path) -> None:
    existing = tmp_path / "Course Outline.pdf"
    existing.write_bytes(b"mine")
    fails("destination_exists", tmp_path)
    assert existing.read_bytes() == b"mine"


@pytest.mark.parametrize(
    ("media", "code"),
    [
        (None, "unsupported_media_type"),
        ("text/html", "unsupported_media_type"),
        ("application/octet-stream", "unsupported_media_type"),
        ("application/pdf, text/plain", "unsupported_media_type"),
        ("application/pdf\r\nX: y", "unsupported_media_type"),
        ("", "unsupported_media_type"),
    ],
)
def test_only_allowlisted_declared_types_are_accepted(
    tmp_path: Path, media: str | None, code: str
) -> None:
    fails(code, tmp_path, PDF, media)


@pytest.mark.parametrize(
    ("data", "media", "code"),
    [
        (b"<html>not a pdf</html>", "application/pdf", "signature_mismatch"),
        (PDF, "text/plain", "signature_mismatch"),
        (docx(), "text/plain", "signature_mismatch"),
        (b"PK\x03\x04nonsense", DOCX_MEDIA_TYPE, "invalid_document"),
        (PDF, DOCX_MEDIA_TYPE, "signature_mismatch"),
        (b"abc\x00def", "text/plain", "signature_mismatch"),
        (b"\xff\xfe\x00bad", "text/plain", "signature_mismatch"),
        (b"\xc3\x28 broken", "text/plain", "invalid_text"),
    ],
)
def test_bytes_must_match_the_declared_type(
    tmp_path: Path, data: bytes, media: str, code: str
) -> None:
    fails(code, tmp_path, data, media)


def test_macro_and_embedded_object_documents_are_refused(tmp_path: Path) -> None:
    fails("invalid_document", tmp_path, docx(extra={"word/vbaProject.bin": b"x"}), DOCX_MEDIA_TYPE)


@pytest.mark.parametrize(
    ("header", "code"),
    [
        ("-1", "invalid_content_length"),
        ("1e3", "invalid_content_length"),
        ("\u0661\u0662", "invalid_content_length"),
        ("99999999999", "too_large"),
        ("5, 5", "invalid_content_length"),
    ],
)
def test_malformed_or_oversized_length_headers_fail_before_reading(
    tmp_path: Path, header: str, code: str
) -> None:
    consumed: list[int] = []

    def watched() -> Iterator[bytes]:
        consumed.append(1)
        yield PDF

    with pytest.raises(a.AttachmentError) as caught:
        ap.download_to_file(
            watched(),
            declared_media_type="application/pdf",
            content_length_header=header,
            title="t",
            directory=tmp_path,
        )
    assert caught.value.code == code
    assert consumed == [] and os.listdir(tmp_path) == []


def test_a_length_that_disagrees_with_the_bytes_is_refused(tmp_path: Path) -> None:
    fails("length_mismatch", tmp_path, PDF, "application/pdf", str(len(PDF) + 1))
    fails("length_mismatch", tmp_path, PDF, "application/pdf", str(len(PDF) - 1))


def test_the_stream_bound_is_enforced_while_streaming_and_the_iterator_is_closed(
    tmp_path: Path,
) -> None:
    closed: list[bool] = []
    pulled: list[int] = []

    def endless() -> Iterator[bytes]:
        try:
            while True:
                pulled.append(1)
                yield b"%PDF-" + b"x" * 1000
        finally:
            closed.append(True)

    with pytest.raises(a.AttachmentError) as caught:
        ap.download_to_file(
            endless(),
            declared_media_type="application/pdf",
            content_length_header=None,
            title="t",
            directory=tmp_path,
            max_bytes=10_000,
        )
    assert caught.value.code == "too_large"
    assert closed == [True] and len(pulled) <= 12
    assert os.listdir(tmp_path) == []


def test_transport_failures_propagate_and_leave_nothing(tmp_path: Path) -> None:
    class Boom(Exception):
        pass

    def broken() -> Iterator[bytes]:
        yield PDF
        raise Boom

    with pytest.raises(Boom):
        ap.download_to_file(
            broken(),
            declared_media_type="application/pdf",
            content_length_header=None,
            title="t",
            directory=tmp_path,
        )
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize("bad", [[], [b""], ["text"], [None], [b"x" * ((1 << 20) + 1)]])
def test_empty_or_malformed_streams_are_refused(tmp_path: Path, bad: list[object]) -> None:
    with pytest.raises(a.AttachmentError):
        ap.download_to_file(
            iter(bad),  # type: ignore[arg-type]
            declared_media_type="application/pdf",
            content_length_header=None,
            title="t",
            directory=tmp_path,
        )
    assert os.listdir(tmp_path) == []


def test_the_destination_is_checked_before_any_stream_is_consumed(tmp_path: Path) -> None:
    consumed: list[int] = []

    def watched() -> Iterator[bytes]:
        consumed.append(1)
        yield PDF

    with pytest.raises(a.AttachmentError) as missing:
        ap.download_to_file(
            watched(),
            declared_media_type="application/pdf",
            content_length_header=None,
            title="t",
            directory=tmp_path / "absent",
        )
    assert missing.value.code == "directory_missing"
    assert consumed == []


def test_a_symlinked_destination_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is not available on this host")
    with pytest.raises(a.AttachmentError) as caught:
        run(link)
    assert caught.value.code == "directory_is_link"
    assert os.listdir(real) == []


@pytest.mark.parametrize(
    "title",
    [
        "../../evil",
        "a/b\\c",
        "C:\\Windows\\x",
        "CON",
        "nul.txt",
        "COM\u00b9",
        "a\u202etxt.exe",
        "\x00",
        "...",
        "   ",
    ],
)
def test_hostile_titles_can_only_ever_become_a_safe_local_name(tmp_path: Path, title: str) -> None:
    result = run(tmp_path, title=title)
    assert result.path.parent == tmp_path.resolve()
    assert re.fullmatch(r"[^/\\:<>|?*\x00-\x1f\u202e]{1,90}\.pdf", result.path.name)
    assert result.path.stem.upper() not in {"CON", "NUL", "COM\u00b9"}


def test_bounds_and_rules_are_validated(tmp_path: Path) -> None:
    for bound in (0, -1, ap.MAX_DOWNLOAD_BYTES + 1):
        with pytest.raises(a.AttachmentError):
            run(tmp_path, max_bytes=bound)
    custom = {"text/csv": ap.MediaRule("csv", lambda data: None)}
    assert run(tmp_path, b"a,b\n", "text/csv", rules=custom).path.name == "Course Outline.csv"


# -- regression tests for gaps found while auditing the safety helpers -----------------------


@pytest.mark.parametrize(
    "url",
    [
        "/d2l/x/..;/y",
        "/d2l/x/%2e%2e;/y",
        "/d2l/x/..%3b/y",
        "/a/.;x/b",
        "/a/%25252e%25252e/b",
        "/a/.%00./b",
        "/a/b%0d%0a",
        "/a/%u002e%u002e/b",
        "/a/..%c0%af/b",
        "/a/\u2025/b",
    ],
)
def test_path_parameter_encoded_control_and_overlong_forms_are_refused(url: str) -> None:
    with pytest.raises(a.AttachmentError) as caught:
        a.relative_same_origin_path(url, origin="https://school.example.edu")
    assert caught.value.code == "cross_origin"


@pytest.mark.parametrize(
    "url", ["/d2l/api/le/1.82/1/content/topics/2/file", "/a/b;jsessionx=1/c", "/a/b%20c"]
)
def test_ordinary_references_remain_accepted(url: str) -> None:
    assert a.relative_same_origin_path(url, origin="https://school.example.edu") == url


@pytest.mark.parametrize(
    "filename",
    [
        "a\u202e.pdf",
        "aux .pdf",
        "con .txt",
        "COM\u00b9.txt",
        "lpt\u00b2.pdf",
        "x" * 101 + ".pdf",
        "a\u2028b.pdf",
        "a\x7f.pdf",
    ],
)
def test_direct_filenames_with_spoofing_reserved_or_oversized_forms_are_refused(
    tmp_path: Path, filename: str
) -> None:
    with pytest.raises(a.AttachmentError) as caught:
        a.write_stream_exclusively([b"x"], tmp_path, filename, max_bytes=10)
    assert caught.value.code == "name_not_portable"
    assert os.listdir(tmp_path) == []


# -- structural guarantees ------------------------------------------------------------------


def test_the_pipeline_is_not_wired_to_any_command_provider_or_network_client() -> None:
    importers = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "attachment_pipeline.py":
            continue
        if "attachment_pipeline" in path.read_text(encoding="utf-8"):
            importers.append(path.name)
    assert importers == []
    tree = ast.parse((SRC / "attachment_pipeline.py").read_text(encoding="utf-8"))
    imported = {
        (node.module or "").split(".")[0]
        if isinstance(node, ast.ImportFrom)
        else alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [node])  # type: ignore[union-attr]
    }
    assert not imported & {
        "httpx",
        "subprocess",
        "socket",
        "urllib",
        "requests",
        "webbrowser",
        "os",
    }
