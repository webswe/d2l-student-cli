"""release_provenance.py: synthetic artifacts only; nothing is published, tagged or executed."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHA = "0123456789abcdef0123456789abcdef01234567"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "release_provenance", ROOT / "scripts" / "release_provenance.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prov = load()


def make_dist(
    directory: Path,
    *,
    name: str = "d2l-student-cli",
    version: str = "0.1.0",
    wheel_version: str | None = None,
) -> None:
    norm = name.replace("-", "_")
    wv = wheel_version or version
    info = f"{norm}-{wv}.dist-info"
    meta = (
        f"Metadata-Version: 2.4\nName: {name}\nVersion: {wv}\nRequires-Python: >=3.11\n"
        "License-Expression: MIT\n"
    )
    with zipfile.ZipFile(directory / f"{norm}-{wv}-py3-none-any.whl", "w") as z:
        z.writestr(f"{info}/METADATA", meta)
        z.writestr(
            f"{info}/entry_points.txt",
            "[console_scripts]\nd2l = d2l_cli:main\nd2l-student = d2l_cli:main\n",
        )
        z.writestr("d2l_cli/__init__.py", "")
    with tarfile.open(directory / f"{norm}-{version}.tar.gz", "w:gz") as t:
        data = b"x"
        member = tarfile.TarInfo(f"{norm}-{version}/PKG-INFO")
        member.size = len(data)
        t.addfile(member, io.BytesIO(data))


def test_a_consistent_record_has_correct_hashes_and_metadata(tmp_path: Path) -> None:
    make_dist(tmp_path)
    record = prov.build_record(tmp_path, commit=SHA, tag="v0.1.0", uv_version="uv 0.11.32")
    assert record["distribution"] == "d2l-student-cli" and record["version"] == "0.1.0"
    assert record["console_scripts"] == ["d2l", "d2l-student"]
    assert record["tag_matches_version"] is True and record["source_commit"] == SHA
    for artifact in record["artifacts"]:
        path = tmp_path / artifact["file"]
        assert artifact["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert artifact["bytes"] == path.stat().st_size
    assert {a["kind"] for a in record["artifacts"]} == {"wheel", "sdist"}


def test_the_tag_is_optional_and_reported_as_unchecked(tmp_path: Path) -> None:
    make_dist(tmp_path)
    record = prov.build_record(tmp_path, commit=SHA, tag=None, uv_version=None)
    assert record["tag"] is None and record["tag_matches_version"] is None


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"commit": "abc"}, "invalid_commit"),
        ({"commit": SHA.upper()}, "invalid_commit"),
        ({"commit": SHA + "0"}, "invalid_commit"),
        ({"tag": "0.1.0"}, "invalid_tag"),
        ({"tag": "v0.1.0\nx"}, "invalid_tag"),
        ({"tag": "v0.2.0"}, "tag_does_not_match_version"),
        ({"uv_version": "x" * 200}, "invalid_uv_version"),
        ({"uv_version": "uv\x1b[31m"}, "invalid_uv_version"),
    ],
)
def test_bad_inputs_fail_with_fixed_codes(
    tmp_path: Path, kwargs: dict[str, str], code: str
) -> None:
    make_dist(tmp_path)
    args = {"commit": SHA, "tag": None, "uv_version": None, **kwargs}
    with pytest.raises(prov.ProvenanceError) as caught:
        prov.build_record(tmp_path, **args)
    assert caught.value.code == code


def test_a_missing_directory_or_wrong_artifact_set_is_refused(tmp_path: Path) -> None:
    with pytest.raises(prov.ProvenanceError) as missing:
        prov.build_record(tmp_path / "nope", commit=SHA, tag=None, uv_version=None)
    assert missing.value.code == "dist_dir_missing"
    with pytest.raises(prov.ProvenanceError) as empty:
        prov.build_record(tmp_path, commit=SHA, tag=None, uv_version=None)
    assert empty.value.code == "expected_one_wheel_and_one_sdist"
    make_dist(tmp_path)
    (tmp_path / "extra-1.0-py3-none-any.whl").write_bytes(b"x")
    with pytest.raises(prov.ProvenanceError) as extra:
        prov.build_record(tmp_path, commit=SHA, tag=None, uv_version=None)
    assert extra.value.code == "expected_one_wheel_and_one_sdist"


def test_artifact_names_must_agree_with_the_metadata(tmp_path: Path) -> None:
    make_dist(tmp_path, version="0.1.0")
    # An sdist carrying a different version than the wheel's metadata.
    (tmp_path / "d2l_student_cli-0.1.0.tar.gz").rename(tmp_path / "d2l_student_cli-0.2.0.tar.gz")
    with pytest.raises(prov.ProvenanceError) as caught:
        prov.build_record(tmp_path, commit=SHA, tag=None, uv_version=None)
    assert caught.value.code == "artifact_names_disagree_with_metadata"


def test_the_cli_prints_json_and_errors_without_paths(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_dist(tmp_path)
    assert prov.main([str(tmp_path), "--commit", SHA, "--tag", "v0.1.0"]) == 0
    printed = capsys.readouterr()
    assert json.loads(printed.out)["schema"].startswith("d2l-student-cli-release-provenance/")
    assert prov.main([str(tmp_path), "--commit", "bad"]) == 1
    error = capsys.readouterr()
    assert error.out == "" and "invalid_commit" in error.err and str(tmp_path) not in error.err


def test_a_corrupt_archive_is_a_fixed_error_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "d2l_student_cli-0.1.0-py3-none-any.whl").write_bytes(b"not a zip")
    (tmp_path / "d2l_student_cli-0.1.0.tar.gz").write_bytes(b"not a tar")
    assert prov.main([str(tmp_path), "--commit", SHA]) == 1
    assert "unreadable_artifact" in capsys.readouterr().err


def test_it_writes_nothing_and_needs_no_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket

    def boom(*_: object, **__: object) -> None:
        raise AssertionError("provenance must stay offline")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    make_dist(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    prov.build_record(tmp_path, commit=SHA, tag=None, uv_version=None)
    assert sorted(p.name for p in tmp_path.iterdir()) == before
