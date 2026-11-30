"""Record what a release candidate's artifacts are, without publishing or tagging anything.

Usage:
    python scripts/release_provenance.py <dist-dir> --commit <40-hex-sha> [--tag vX.Y.Z]
                                          [--uv-version TEXT]

Reads the wheel and sdist in ``<dist-dir>`` (never extracts or runs them) and prints one JSON
record to stdout: SHA-256 and size of each artifact, the distribution name and version from the
wheel metadata, the console scripts, the Python and platform that ran this check, the source commit
you name, and whether the tag you name matches the package version. It writes no file, runs no
command, contacts nothing, and reads no credential.

Exit status 0 means the record is consistent (exactly one wheel and one sdist, matching names and
versions, a valid commit id, and a tag equal to ``v<version>`` when given). It does not replace
``scripts/verify_dist.py``, which inspects contents; run both. The record is evidence for a human
reviewer, not a signature.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

SHA_RE = re.compile(r"[0-9a-f]{40}")
TAG_RE = re.compile(r"v\d+\.\d+\.\d+(?:[A-Za-z0-9.+-]{0,20})?")
UV_RE = re.compile(r"[A-Za-z0-9 .()+_,:-]{1,80}")
MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


class ProvenanceError(Exception):
    """Fixed code; never a path or file content."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _digest(path: Path) -> tuple[str, int]:
    size = path.stat().st_size
    if size > MAX_ARTIFACT_BYTES:
        raise ProvenanceError("artifact_too_large")
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest(), size


def _metadata(wheel: Path) -> dict[str, Any]:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        meta_names = [n for n in names if n.endswith(".dist-info/METADATA")]
        entry_names = [n for n in names if n.endswith(".dist-info/entry_points.txt")]
        if len(meta_names) != 1:
            raise ProvenanceError("wheel_metadata_missing")
        meta = archive.read(meta_names[0]).decode("utf-8", "replace")
        entry = archive.read(entry_names[0]).decode("utf-8", "replace") if entry_names else ""
    fields: dict[str, str] = {}
    for key in ("Name", "Version", "Requires-Python", "License-Expression"):
        match = re.search(rf"^{key}: (.+)$", meta, re.MULTILINE)
        fields[key] = match.group(1).strip() if match else ""
    scripts = sorted(
        line.split("=", 1)[0].strip()
        for line in entry.splitlines()
        if "=" in line and not line.startswith("[")
    )
    return {
        "name": fields["Name"],
        "version": fields["Version"],
        "requires_python": fields["Requires-Python"],
        "license_expression": fields["License-Expression"],
        "console_scripts": scripts,
        "entries": len(names),
    }


def _sdist_entries(sdist: Path) -> int:
    with tarfile.open(sdist, "r:gz") as archive:
        return len(archive.getnames())


def build_record(dist_dir: Path, *, commit: str, tag: str | None, uv_version: str | None) -> dict:
    if not SHA_RE.fullmatch(commit):
        raise ProvenanceError("invalid_commit")
    if tag is not None and not TAG_RE.fullmatch(tag):
        raise ProvenanceError("invalid_tag")
    if uv_version is not None and not UV_RE.fullmatch(uv_version):
        raise ProvenanceError("invalid_uv_version")
    if not dist_dir.is_dir():
        raise ProvenanceError("dist_dir_missing")
    wheels = sorted(p for p in dist_dir.iterdir() if p.is_file() and p.suffix == ".whl")
    sdists = sorted(p for p in dist_dir.iterdir() if p.is_file() and p.name.endswith(".tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise ProvenanceError("expected_one_wheel_and_one_sdist")
    wheel, sdist = wheels[0], sdists[0]
    info = _metadata(wheel)
    normalized = re.sub(r"[-_.]+", "_", info["name"]).lower()
    expected_wheel = f"{normalized}-{info['version']}-"
    expected_sdist = f"{normalized}-{info['version']}.tar.gz"
    if not wheel.name.lower().startswith(expected_wheel) or sdist.name.lower() != expected_sdist:
        raise ProvenanceError("artifact_names_disagree_with_metadata")
    tag_matches: bool | None = None
    if tag is not None:
        tag_matches = tag == f"v{info['version']}"
        if not tag_matches:
            raise ProvenanceError("tag_does_not_match_version")
    wheel_hash, wheel_size = _digest(wheel)
    sdist_hash, sdist_size = _digest(sdist)
    return {
        "schema": "d2l-student-cli-release-provenance/1",
        "source_commit": commit,
        "tag": tag,
        "tag_matches_version": tag_matches,
        "distribution": info["name"],
        "version": info["version"],
        "requires_python": info["requires_python"],
        "license_expression": info["license_expression"],
        "console_scripts": info["console_scripts"],
        "artifacts": [
            {
                "kind": "wheel",
                "file": wheel.name,
                "sha256": wheel_hash,
                "bytes": wheel_size,
                "entries": info["entries"],
            },
            {
                "kind": "sdist",
                "file": sdist.name,
                "sha256": sdist_hash,
                "bytes": sdist_size,
                "entries": _sdist_entries(sdist),
            },
        ],
        "checked_with": {
            "python": platform.python_version(),
            "platform": platform.platform(terse=True),
            "uv": uv_version,
        },
        "note": "Evidence for a human reviewer; not a signature. Run scripts/verify_dist.py too.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record release-candidate artifact provenance.")
    parser.add_argument("dist_dir", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tag")
    parser.add_argument("--uv-version")
    options = parser.parse_args(argv)
    try:
        record = build_record(
            options.dist_dir, commit=options.commit, tag=options.tag, uv_version=options.uv_version
        )
    except (ProvenanceError, zipfile.BadZipFile, tarfile.TarError, OSError) as exc:
        code = exc.code if isinstance(exc, ProvenanceError) else "unreadable_artifact"
        print(f"error: {code}", file=sys.stderr)
        return 1
    print(json.dumps(record, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
