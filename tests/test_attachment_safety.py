"""Provider-independent attachment helpers: fictional payloads and local doubles only."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from d2l_cli import attachment_safety as a
from d2l_cli.attachment_safety import (
    AttachmentError,
    check_media_type,
    relative_same_origin_path,
    safe_attachment_filename,
    validate_content_length,
    write_stream_exclusively,
)

EXT = frozenset({"pdf", "docx", "txt"})
ORIGIN = "https://school.example.edu"


def name(title: str, ext: str = "pdf") -> str:
    return safe_attachment_filename(title, extension=ext, allowed_extensions=EXT)


def code(call: object) -> str:
    with pytest.raises(AttachmentError) as caught:
        call()  # type: ignore[operator]
    return caught.value.code


# -------------------------------------------------------------------- filenames


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Course Syllabus", "Course Syllabus.pdf"),
        ("../../etc/passwd", "etcpasswd.pdf"),
        ('a\\b/c:d*e?f"g<h>i|j', "abcdefghij.pdf"),
        ("report\x00\x1b[31m\r\n.exe", "report31m.exe.pdf"),
        ("  .hidden.  ", "hidden.pdf"),
        ("trailing dots...", "trailing dots.pdf"),
        ("Física — Programa de curso", "Física Programa de curso.pdf"),
        ("日本語のシラバス", "日本語のシラバス.pdf"),
        ("evil\u202egnp.exe", "evilgnp.exe.pdf"),  # bidi override removed
        ("", "file.pdf"),
        ("...", "file.pdf"),
        ("###", "file.pdf"),
        ("CON", "file-CON.pdf"),
        ("nul.txt", "file-nul.txt.pdf"),
        ("COM1", "file-COM1.pdf"),
        ("x" * 500, "x" * 80 + ".pdf"),
    ],
)
def test_filenames_are_local_portable_and_never_paths(title: str, expected: str) -> None:
    result = name(title)
    assert result == expected
    assert os.path.basename(result) == result and "/" not in result and "\\" not in result
    assert not result.startswith(".") and not result.split(".")[0].endswith(" ")
    assert all(ord(c) >= 32 for c in result)


def test_filename_uses_nfc_so_equal_titles_give_equal_names() -> None:
    assert name("Café") == name("Café")


@pytest.mark.parametrize(
    "ext", ["exe", "bat", "ps1", "", ".", "pdf.exe", "PDF ", "p/df", "docx\x00"]
)
def test_extension_must_be_allowlisted_and_never_comes_from_the_title(ext: str) -> None:
    assert code(lambda: name("x", ext)) == "extension_not_allowed"


@pytest.mark.parametrize("ext", ["pdf", "PDF", ".pdf", ".DOCX", "txt"])
def test_allowlisted_extensions_are_normalized(ext: str) -> None:
    assert name("x", ext) == f"x.{ext.lower().lstrip('.')}"


def test_title_extension_is_not_trusted() -> None:
    assert name("notes.exe", "txt") == "notes.exe.txt"  # the dot stays inert text


# --------------------------------------------------------------- content length


def test_content_length_accepts_plain_decimal_and_absent() -> None:
    assert validate_content_length(None, max_bytes=100) is None
    assert validate_content_length("0", max_bytes=100) == 0
    assert validate_content_length("100", max_bytes=100) == 100


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("101", "too_large"),
        ("-1", "invalid_content_length"),
        ("+5", "invalid_content_length"),
        ("1e3", "invalid_content_length"),
        ("0x10", "invalid_content_length"),
        ("5, 5", "invalid_content_length"),
        (" 5", "invalid_content_length"),
        ("", "invalid_content_length"),
        ("٣", "invalid_content_length"),  # Arabic-indic digit
        ("１２", "invalid_content_length"),  # full-width digits
        ("9" * 13, "invalid_content_length"),
    ],
)
def test_content_length_rejects_malformed_or_oversized(header: str, expected: str) -> None:
    assert code(lambda: validate_content_length(header, max_bytes=100)) == expected


# ------------------------------------------------------------------- media type


def test_media_type_is_allowlisted_and_normalized() -> None:
    allowed = frozenset({"application/pdf", "text/plain"})
    assert check_media_type("Application/PDF; charset=binary", allowed) == "application/pdf"
    assert check_media_type(" text/plain ;x=1", allowed) == "text/plain"
    for bad in (None, "", "application/zip", "text/html", "application/pdf\r\nX: y", "pdf", "*/*"):
        assert code(lambda b=bad: check_media_type(b, allowed)) == "unsupported_media_type"  # type: ignore[misc]


# ----------------------------------------------------------------- origin check


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("/d2l/api/le/1.90/5/content/topics/9/file", "/d2l/api/le/1.90/5/content/topics/9/file"),
        ("/a/b?x=1&y=2", "/a/b?x=1&y=2"),
        (f"{ORIGIN}/a/b", "/a/b"),
        ("HTTPS://SCHOOL.example.edu:443/a", "/a"),
    ],
)
def test_same_origin_references_become_relative_paths(url: str, expected: str) -> None:
    assert relative_same_origin_path(url, origin=ORIGIN) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "//evil.test/a",
        "///evil.test/a",
        "http://school.example.edu/a",  # downgrade
        "https://evil.test/a",
        "https://school.example.edu.evil.test/a",
        "https://school.example.edu@evil.test/a",
        "https://user:pw@school.example.edu/a",
        "https://school.example.edu:8443/a",
        "https://school.example.edu:99999/a",
        "https://schóol.example.edu/a",
        "ftp://school.example.edu/a",
        "javascript:alert(1)",
        "data:text/plain,hi",
        "a/b",
        "?x=1",
        "/a#frag",
        "/a/../b",
        "/a/./b",
        "/a/%2e%2e/b",
        "/a/%252e%252e/b",
        "/a\\b",
        "/a\nb",
        "/a b",
        "/a\x00b",
        "x" * 2001,
    ],
)
def test_cross_origin_or_ambiguous_references_are_refused(url: str) -> None:
    assert code(lambda: relative_same_origin_path(url, origin=ORIGIN)) == "cross_origin"


def test_a_non_https_origin_is_refused() -> None:
    assert code(lambda: relative_same_origin_path("/a", origin="http://school.example.edu")) == (
        "cross_origin"
    )


# ------------------------------------------------------------------ streaming


def chunks(*parts: bytes) -> Iterator[bytes]:
    yield from parts


def temp_names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def test_stream_publishes_exact_bytes_and_leaves_no_temporary(tmp_path: Path) -> None:
    target = write_stream_exclusively(
        chunks(b"%PDF-1.7\n", b"body", b"\xe2\x9c\x93"),
        tmp_path,
        "doc.pdf",
        max_bytes=100,
        expected_length=16,
    )
    assert target.read_bytes() == b"%PDF-1.7\nbody\xe2\x9c\x93"
    assert temp_names(tmp_path) == ["doc.pdf"]


def test_stream_over_the_bound_is_aborted_without_reading_the_rest(tmp_path: Path) -> None:
    consumed: list[int] = []

    def endless() -> Iterator[bytes]:
        while True:
            consumed.append(1)
            yield b"x" * 10

    assert code(lambda: write_stream_exclusively(endless(), tmp_path, "d.pdf", max_bytes=45)) == (
        "too_large"
    )
    assert len(consumed) <= 6  # stopped at the first chunk crossing the bound
    assert temp_names(tmp_path) == []


def test_stream_that_fails_midway_cleans_up(tmp_path: Path) -> None:
    def broken() -> Iterator[bytes]:
        yield b"partial"
        raise ConnectionError("secret transport detail")

    with pytest.raises(ConnectionError):  # a transport error is the caller's to translate
        write_stream_exclusively(broken(), tmp_path, "d.pdf", max_bytes=100)
    assert temp_names(tmp_path) == []


def test_stream_generator_is_closed_on_abort(tmp_path: Path) -> None:
    closed: list[bool] = []

    def gen() -> Iterator[bytes]:
        try:
            yield b"x" * 60
            yield b"y"
        finally:
            closed.append(True)

    assert code(lambda: write_stream_exclusively(gen(), tmp_path, "d.pdf", max_bytes=50)) == (
        "too_large"
    )
    assert closed == [True]


@pytest.mark.parametrize(
    ("parts", "expected_length", "expected"),
    [
        ((b"abc",), 4, "length_mismatch"),
        ((b"abcd",), 3, "length_mismatch"),
        ((), None, "empty"),
        ((b"",), None, "empty"),
        (("text",), None, "invalid_stream"),
        ((None,), None, "invalid_stream"),
    ],
)
def test_stream_rejects_truncated_empty_and_malformed_bodies(
    tmp_path: Path, parts: tuple[object, ...], expected_length: int | None, expected: str
) -> None:
    result = code(
        lambda: write_stream_exclusively(
            iter(parts),  # type: ignore[arg-type]
            tmp_path,
            "d.pdf",
            max_bytes=100,
            expected_length=expected_length,
        )
    )
    assert result == expected
    assert temp_names(tmp_path) == []


def test_stream_never_overwrites(tmp_path: Path) -> None:
    (tmp_path / "d.pdf").write_bytes(b"original")
    assert code(
        lambda: write_stream_exclusively(chunks(b"new"), tmp_path, "d.pdf", max_bytes=9)
    ) == ("destination_exists")
    assert (tmp_path / "d.pdf").read_bytes() == b"original"
    assert temp_names(tmp_path) == ["d.pdf"]


def test_file_created_during_the_download_is_not_replaced(tmp_path: Path) -> None:
    def racing() -> Iterator[bytes]:
        yield b"data"
        (tmp_path / "d.pdf").write_bytes(b"won the race")  # appears after validation
        yield b"more"

    assert code(lambda: write_stream_exclusively(racing(), tmp_path, "d.pdf", max_bytes=99)) == (
        "destination_exists"
    )
    assert (tmp_path / "d.pdf").read_bytes() == b"won the race"
    assert temp_names(tmp_path) == ["d.pdf"]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "../d.pdf",
        "sub/d.pdf",
        "sub\\d.pdf",
        ".hidden.pdf",
        "CON.pdf",
        "d.pdf.",
        "d.pdf ",
        "a:b.pdf",
    ],
)
def test_stream_rejects_non_portable_or_path_like_names(tmp_path: Path, bad: str) -> None:
    assert code(lambda: write_stream_exclusively(chunks(b"x"), tmp_path, bad, max_bytes=9)) == (
        "name_not_portable"
    )
    assert temp_names(tmp_path) == []


def test_stream_rejects_missing_directory_and_bad_bounds(tmp_path: Path) -> None:
    missing = tmp_path / "nope"
    assert code(lambda: write_stream_exclusively(chunks(b"x"), missing, "d.pdf", max_bytes=9)) == (
        "directory_missing"
    )
    plain = tmp_path / "plain.txt"
    plain.write_text("x", encoding="utf-8")
    assert code(lambda: write_stream_exclusively(chunks(b"x"), plain, "d.pdf", max_bytes=9)) == (
        "directory_missing"
    )
    for kwargs in ({"max_bytes": 0}, {"max_bytes": 5, "expected_length": 6}):
        assert code(
            lambda k=kwargs: write_stream_exclusively(chunks(b"x"), tmp_path, "d.pdf", **k)
        ) == (  # type: ignore[misc]
            "invalid_bound"
        )


def test_stream_refuses_a_symlinked_directory(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this host")
    assert code(lambda: write_stream_exclusively(chunks(b"x"), link, "d.pdf", max_bytes=9)) == (
        "directory_is_link"
    )
    assert list(real.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="directory junctions are a Windows feature")
def test_stream_refuses_a_junctioned_directory(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    junction = tmp_path / "junction"
    made = subprocess.run(  # noqa: S603
        ["cmd", "/c", "mklink", "/J", str(junction), str(real)],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("junction creation unavailable")
    assert code(lambda: write_stream_exclusively(chunks(b"x"), junction, "d.pdf", max_bytes=9)) == (
        "directory_is_link"
    )
    assert list(real.iterdir()) == []


def test_dangling_symlink_destination_is_not_written_through(tmp_path: Path) -> None:
    victim = tmp_path / "victim.txt"
    try:
        os.symlink(victim, tmp_path / "d.pdf")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable on this host")
    assert code(lambda: write_stream_exclusively(chunks(b"x"), tmp_path, "d.pdf", max_bytes=9)) == (
        "destination_exists"
    )
    assert not victim.exists()


def test_link_and_fsync_failures_fail_closed_and_clean_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(*_: object) -> None:
        raise OSError("hard links unsupported")

    monkeypatch.setattr(a.os, "link", no_link)
    assert code(lambda: write_stream_exclusively(chunks(b"x"), tmp_path, "d.pdf", max_bytes=9)) == (
        "publish_failed"
    )
    assert temp_names(tmp_path) == []
    monkeypatch.undo()

    def bad_fsync(_: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(a.os, "fsync", bad_fsync)
    assert code(lambda: write_stream_exclusively(chunks(b"x"), tmp_path, "d.pdf", max_bytes=9)) == (
        "write_failed"
    )
    assert temp_names(tmp_path) == []


def test_errors_never_contain_paths_or_data(tmp_path: Path) -> None:
    (tmp_path / "private-name.pdf").write_bytes(b"x")
    with pytest.raises(AttachmentError) as caught:
        write_stream_exclusively(chunks(b"SECRET"), tmp_path, "private-name.pdf", max_bytes=9)
    assert str(caught.value) == "destination_exists"
    assert "private" not in repr(caught.value) and str(tmp_path) not in repr(caught.value)


def test_helpers_are_not_wired_into_any_command() -> None:
    """The module is inert: no CLI/service imports it until provider evidence exists."""
    from pathlib import Path as P

    users = [
        p.name
        for p in P(a.__file__).parent.glob("*.py")
        if p.name not in {"attachment_safety.py", "attachment_pipeline.py"}
        and "attachment_safety" in p.read_text(encoding="utf-8")
    ]
    assert users == []  # attachment_pipeline.py is the one inert, equally unwired consumer
