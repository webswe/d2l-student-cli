"""The distribution inspection script: synthetic archives only (nothing is built or installed)."""

from __future__ import annotations

import importlib.util
import io
import tarfile
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "verify_dist_under_test", ROOT / "scripts/verify_dist.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify = load_script()
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
PROJECT = PYPROJECT["project"]
NAME, VERSION = PROJECT["name"].replace("-", "_"), PROJECT["version"]
# The import package may differ from the distribution name (``module-name``).
MODULE = PYPROJECT.get("tool", {}).get("uv", {}).get("build-backend", {}).get("module-name", NAME)


def write_dist(
    directory: Path,
    *,
    extra_wheel: dict[str, str] | None = None,
    extra_sdist: dict[str, str] | None = None,
) -> None:
    info = f"{NAME}-{VERSION}.dist-info"
    metadata = (
        f"Metadata-Version: 2.4\nName: {PROJECT['name']}\nVersion: {VERSION}\n"
        f"Requires-Python: {PROJECT['requires-python']}\n"
        f"License-Expression: {PROJECT.get('license', 'MIT')}\n"
    )
    wheel_files = {
        f"{info}/METADATA": metadata,
        f"{info}/entry_points.txt": "[console_scripts]\nd2l = d2l_cli:main\n",
        f"{info}/licenses/LICENSE": "MIT License\n",
        f"{MODULE}/cli.py": "print('hi')\n",
        **(extra_wheel or {}),
    }
    with zipfile.ZipFile(directory / f"{NAME}-{VERSION}-py3-none-any.whl", "w") as archive:
        for name, text in wheel_files.items():
            archive.writestr(name, text)
    sdist_files = {
        "LICENSE": "MIT License\n",
        "pyproject.toml": "[project]\n",
        **(extra_sdist or {}),
    }
    with tarfile.open(directory / f"{NAME}-{VERSION}.tar.gz", "w:gz") as archive:
        for name, text in sdist_files.items():
            data = text.encode("utf-8")
            member = tarfile.TarInfo(f"{NAME}-{VERSION}/{name}")
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


def run(directory: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.chdir(ROOT)
    code = verify.main(["verify_dist.py", str(directory)])
    return code, capsys.readouterr().out


def test_a_clean_synthetic_distribution_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_dist(tmp_path)
    code, out = run(tmp_path, monkeypatch, capsys)
    assert code == 0 and out.rstrip().endswith("OK")


@pytest.mark.parametrize(
    "text",
    [
        "see C:\\Users\\jsmith\\Documents\\x",
        "see c:/users/jsmith/x",
        "cwd /Users/jsmith/project",
        "cwd /home/jsmith/project",
        "D:\\Users\\Jane Doe\\x".replace(" ", "_"),
        "contact jane.doe@gmail.com",
        "contact someone@university.edu",
        "mailto:first.last@company.org",
    ],
)
def test_concrete_user_paths_and_personal_emails_are_flagged(text: str) -> None:
    assert verify.scan_text("file.txt", text), text


@pytest.mark.parametrize(
    "text",
    [
        "see C:\\Users\\<you>\\Documents",
        "see C:\\Users\\%USERNAME%\\AppData",
        "see C:\\Users\\{user}\\x",
        "see C:\\Users\\Public\\x",
        "see /home/<user>/x and /Users/name/x",
        "GET /d2l/api/lp/1.30/users/whoami",
        "route /users/whoami and /home page",
        "decorator @app.command('x') and @pytest.fixture",
        "git config user.email 270747932+webswe@users.noreply.github.com",
        "mail me at student@example.com or a@b.example.org or x@mail.invalid or y@host.test",
        "no private data here at all",
    ],
)
def test_placeholders_routes_decorators_and_reserved_addresses_are_allowed(text: str) -> None:
    assert verify.scan_text("file.txt", text) == [], text


def test_a_leaked_path_in_the_wheel_or_sdist_fails_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_dist(
        tmp_path, extra_wheel={f"{NAME}/leak.py": "ROOT = 'C:\\\\Users\\\\jsmith\\\\repo'\n"}
    )
    code, out = run(tmp_path, monkeypatch, capsys)
    assert code == 1 and f"local user path in {NAME}/leak.py" in out
    assert "jsmith" not in out  # the report names the file, never the leaked value
    other = tmp_path / "second"
    other.mkdir()
    write_dist(other, extra_sdist={"docs/notes.md": "owner: jane.doe@gmail.com\n"})
    code, out = run(other, monkeypatch, capsys)
    assert code == 1 and "email address in docs/notes.md" in out and "jane.doe" not in out


def test_forbidden_files_are_still_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_dist(tmp_path, extra_sdist={"tests/test_x.py": "pass\n", ".env": "X=1\n"})
    code, out = run(tmp_path, monkeypatch, capsys)
    assert code == 1 and "forbidden file in distribution" in out


def test_missing_license_or_console_script_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    write_dist(tmp_path)
    wheel = next(tmp_path.glob("*.whl"))
    wheel.unlink()
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(f"{NAME}/cli.py", "pass\n")
    code, out = run(tmp_path, monkeypatch, capsys)
    assert code == 1 and "wheel missing" in out


def test_a_renamed_distribution_keeps_its_import_package_through_module_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rehearsal of a distribution rename: wheel/sdist names change, the import package does not."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "pyproject.toml").write_text(
        "[project]\n"
        'name = "d2l-student-cli"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n'
        'license = "MIT"\n'
        '[tool.uv.build-backend]\nmodule-name = "d2l_cli"\n',
        encoding="utf-8",
    )
    dist = tmp_path / "dist"
    dist.mkdir()
    info = "d2l_student_cli-0.1.0.dist-info"
    with zipfile.ZipFile(dist / "d2l_student_cli-0.1.0-py3-none-any.whl", "w") as archive:
        archive.writestr(
            f"{info}/METADATA",
            "Version: 0.1.0\nRequires-Python: >=3.11\nLicense-Expression: MIT\n",
        )
        archive.writestr(f"{info}/entry_points.txt", "[console_scripts]\nd2l = d2l_cli:main\n")
        archive.writestr(f"{info}/licenses/LICENSE", "MIT\n")
        archive.writestr("d2l_cli/cli.py", "pass\n")
    with tarfile.open(dist / "d2l_student_cli-0.1.0.tar.gz", "w:gz") as archive:
        data = b"MIT\n"
        member = tarfile.TarInfo("d2l_student_cli-0.1.0/LICENSE")
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    monkeypatch.chdir(project)
    assert verify.main(["verify_dist.py", str(dist)]) == 0
    assert capsys.readouterr().out.rstrip().endswith("OK")
