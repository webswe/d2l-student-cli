"""Security regression battery for the origin and subprocess trust boundaries (J1).

Pure checks only: no network, no credential store, no real ``d2l`` execution.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from d2l_cli.client.errors import InvalidBaseURLError
from d2l_cli.client.http import canonical_origin
from d2l_cli.config import load_config

SRC = Path(__file__).resolve().parent.parent / "src" / "d2l_cli"


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("https://school.example.edu", "https://school.example.edu"),
        ("https://school.example.edu/", "https://school.example.edu"),
        ("HTTPS://SCHOOL.example.edu:443/", "https://school.example.edu"),
        ("https://school.example.edu:8443", "https://school.example.edu:8443"),
    ],
)
def test_accepted_origins_are_canonicalized(value: str, origin: str) -> None:
    assert canonical_origin(value) == origin


@pytest.mark.parametrize(
    "value",
    [
        "http://school.example.edu",  # cleartext would expose the Cookie header
        "ftp://school.example.edu",
        "//school.example.edu",
        "school.example.edu",
        "",
        " https://school.example.edu",
        "https://school.example.edu ",
        "https://school.example.edu\n",
        "https://school.example.edu\x00",
        "https://user:pw@school.example.edu",
        "https://school.example.edu@evil.test",
        "https://school.example.edu\\@evil.test",
        "https://evil.test\\.school.example.edu",
        "https://school.example.edu.",  # trailing dot is a different origin string
        "https://school.example.edu:0",
        "https://school.example.edu:65536",
        "https://school.example.edu:443:443",
        "https://school.example.edu/path",
        "https://school.example.edu/%2e%2e",
        "https://school.example.edu//",
        "https://school.example.edu?x=1",
        "https://school.example.edu#frag",
        "https://school .example.edu",
        "https://school_example.edu",
        "https://-school.example.edu",
        "https://%73chool.example.edu",
        "https://scho​ol.example.edu",
        "https://ＳＣＨＯＯＬ.example.edu",  # full-width letters
        "https://пример.example",  # non-ASCII host
        "https://[::1]/",
        "https://.example.edu",
    ],
)
def test_unsafe_or_ambiguous_origins_are_refused(value: str) -> None:
    with pytest.raises(InvalidBaseURLError):
        canonical_origin(value)


def test_refusal_never_echoes_the_rejected_value() -> None:
    secret = "https://user:SECRETPASSWORD@school.example.edu"
    with pytest.raises(InvalidBaseURLError) as caught:
        canonical_origin(secret)
    assert "SECRETPASSWORD" not in str(caught.value) and "school" not in str(caught.value)


def test_environment_override_is_validated_before_anything_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("D2L_CLI_BASE_URL", "http://school.example.edu")
    with pytest.raises(InvalidBaseURLError):
        load_config()
    monkeypatch.setenv("D2L_CLI_BASE_URL", "https://school.example.edu")
    assert load_config().base_url == "https://school.example.edu"


def test_the_only_subprocess_call_site_is_the_documented_snapshot_adapter() -> None:
    """A new process launch is a new trust boundary: it must be reviewed, not slip in."""
    launchers = {"subprocess", "os.system", "os.popen", "os.startfile", "webbrowser", "pty"}
    users: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {a.name for a in node.names if a.name.split(".")[0] in launchers}
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in launchers:
                    found.add(node.module)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                dotted = f"{node.value.id}.{node.attr}"
                if dotted in launchers:
                    found.add(dotted)
        if found:
            users[path.name] = found
    assert users == {"agent_integration.py": {"subprocess"}}


def test_the_snapshot_adapter_never_uses_a_shell_and_passes_fixed_arguments() -> None:
    tree = ast.parse((SRC / "agent_integration.py").read_text(encoding="utf-8"))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "run"
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "subprocess"
    ]
    assert len(calls) == 1
    call = calls[0]
    assert not any(k.arg == "shell" for k in call.keywords)  # default False; never enabled
    argv = call.args[0]
    assert isinstance(argv, ast.List) and isinstance(argv.elts[1], ast.Constant)
    assert argv.elts[1].value == "snapshot"
    assert {k.arg for k in call.keywords} >= {"timeout", "capture_output", "check"}


def test_no_dynamic_code_execution_or_unsafe_deserialization_in_the_package() -> None:
    banned_calls = {"eval", "exec", "compile", "__import__"}
    banned_modules = {"pickle", "marshal", "shelve", "ctypes", "yaml"}
    problems: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in banned_calls:
                    problems.append(f"{path.name}: {node.func.id}()")
            if isinstance(node, ast.Import):
                problems += [
                    f"{path.name}: import {a.name}"
                    for a in node.names
                    if a.name.split(".")[0] in banned_modules
                ]
            if (
                isinstance(node, ast.ImportFrom)
                and (node.module or "").split(".")[0] in banned_modules
            ):
                problems.append(f"{path.name}: from {node.module}")
    assert problems == []
