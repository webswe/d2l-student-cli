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
        "https://scho\u200bol.example.edu",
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


_LAUNCHERS = {
    "subprocess",
    "os.system",
    "os.popen",
    "os.startfile",
    "os.spawnl",
    "os.spawnv",
    "os.execv",
    "os.execl",
    "os.execvp",
    "os.execve",
    "os.spawnvp",
    "os.spawnve",
    "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
    "importlib.import_module",
    "multiprocessing",
    "webbrowser",
    "pty",
}


def launcher_users(sources: dict[str, str]) -> dict[str, set[str]]:
    """Map each module that can start a process (or open one indirectly) to what it uses."""
    users: dict[str, set[str]] = {}
    for name, text in sorted(sources.items()):
        found: set[str] = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                found |= {a.name for a in node.names if a.name.split(".")[0] in _LAUNCHERS}
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in _LAUNCHERS:
                    found.add(node.module)
                found |= {
                    f"{node.module}.{a.name}"
                    for a in node.names
                    if f"{node.module}.{a.name}" in _LAUNCHERS
                }
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                dotted = f"{node.value.id}.{node.attr}"
                if dotted in _LAUNCHERS:
                    found.add(dotted)
        if found:
            users[name] = found
    return users


def _package_sources() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(SRC.rglob("*.py"))}


def test_the_only_subprocess_call_site_is_the_documented_snapshot_adapter() -> None:
    """A new process launch is a new trust boundary: it must be reviewed, not slip in."""
    assert launcher_users(_package_sources()) == {"agent_integration.py": {"subprocess"}}


# --- Reviewed process management in agent_integration.py -------------------------------------
#
# Exactly two launch sites are reviewed: the bounded ``Popen`` of the fixed ``d2l`` argument array
# in ``_run_bounded`` and the Windows best-effort ``taskkill`` of that child's tree in
# ``_kill_tree``. The audit below allowlists those sites by function *and* shape, so any other
# launch, any shell, any extra Popen option or any different taskkill command line is reported.
# It does not claim the runner is a sandbox or that taskkill contains escaped descendants.

_SUBPROCESS_NAMES = {"Popen", "run", "PIPE", "DEVNULL", "TimeoutExpired", "SubprocessError"}
_POPEN_KEYWORDS = {"stdin", "stdout", "stderr", "shell", "start_new_session"}
_RUN_KEYWORDS = {"stdin", "stdout", "stderr", "timeout", "check", "shell"}
_REVIEWED_SITES = [("_kill_tree", "run"), ("_run_bounded", "Popen")]


def _is_subprocess_attr(node: ast.AST | None, name: str | None = None) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "subprocess"
        and (name is None or node.attr == name)
    )


def _shell_is_off(call: ast.Call) -> bool:
    values = [k.value for k in call.keywords if k.arg == "shell"]
    return all(isinstance(v, ast.Constant) and v.value is False for v in values)


def _keywords_ok(call: ast.Call, allowed: set[str]) -> bool:
    names = [k.arg for k in call.keywords]
    return None not in names and set(names) <= allowed and len(names) == len(set(names))


def _is_const(node: ast.AST | None, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value == value


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _taskkill_command_is_reviewed(cmd: ast.expr | None) -> bool:
    return (
        isinstance(cmd, ast.List)
        and len(cmd.elts) == 5
        and isinstance(cmd.elts[0], ast.Name)
        and cmd.elts[0].id == "taskkill"
        and _is_const(cmd.elts[1], "/PID")
        and ast.unparse(cmd.elts[2]) == "str(process.pid)"
        and _is_const(cmd.elts[3], "/T")
        and _is_const(cmd.elts[4], "/F")
    )


def audit_agent_subprocess_use(source: str) -> list[str]:  # noqa: C901 - one linear checklist
    """Return every deviation from the reviewed process-management code (empty when none)."""
    tree = ast.parse(source)
    parent: dict[int, ast.AST] = {}
    scope: dict[int, str] = {}

    def walk(node: ast.AST, fn: str) -> None:
        for child in ast.iter_child_nodes(node):
            parent[id(child)] = node
            inner = child.name if isinstance(child, ast.FunctionDef) else fn
            scope[id(child)] = inner
            walk(child, inner)

    walk(tree, "<module>")
    problems: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] == "subprocess" and a.asname for a in node.names):
                problems.append("subprocess must not be aliased")
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "subprocess":
            problems.append("from-import of subprocess")

    for node in ast.walk(tree):
        # `getattr(subprocess, "run")`, `x = subprocess`, passing the module around, etc.
        if isinstance(node, ast.Name) and node.id == "subprocess":
            above = parent.get(id(node))
            if not (isinstance(above, ast.Attribute) and above.value is node):
                problems.append("subprocess used other than as a direct `subprocess.<name>`")

    sites: list[tuple[str, str]] = []
    calls: dict[tuple[str, str], ast.Call] = {}
    for node in ast.walk(tree):
        if not _is_subprocess_attr(node):
            continue
        assert isinstance(node, ast.Attribute)
        where = scope[id(node)]
        if node.attr not in _SUBPROCESS_NAMES:
            problems.append(f"unreviewed subprocess.{node.attr} in {where}")
        elif node.attr in {"Popen", "run"}:
            above = parent[id(node)]
            if isinstance(above, ast.Call) and above.func is node:
                sites.append((where, node.attr))
                calls[(where, node.attr)] = above
                continue
            chain, in_annotation = above, False
            while id(chain) in parent:
                in_annotation |= isinstance(chain, ast.arg)
                chain = parent[id(chain)]
            if not in_annotation:
                problems.append(f"subprocess.{node.attr} referenced without being called")
    if sorted(sites) != _REVIEWED_SITES:
        problems.append(f"launch sites differ from the reviewed set: {sorted(sites)}")

    popen = calls.get(("_run_bounded", "Popen"))
    if popen is not None:
        argv = popen.args[0] if len(popen.args) == 1 else None
        if not (isinstance(argv, ast.Name) and argv.id == "argv"):
            problems.append("Popen must receive the plain `argv` parameter")
        if not _keywords_ok(popen, _POPEN_KEYWORDS) or not _shell_is_off(popen):
            problems.append("Popen has an unreviewed keyword or enables a shell")
        if not (
            _is_subprocess_attr(_keyword(popen, "stdin"), "DEVNULL")
            and _is_subprocess_attr(_keyword(popen, "stderr"), "DEVNULL")
        ):
            problems.append("Popen must close stdin and discard stderr")

    kill = calls.get(("_kill_tree", "run"))
    if kill is not None:
        if not _taskkill_command_is_reviewed(kill.args[0] if len(kill.args) == 1 else None):
            problems.append("the taskkill command line differs from the reviewed one")
        if not _keywords_ok(kill, _RUN_KEYWORDS) or not _shell_is_off(kill):
            problems.append("taskkill run has an unreviewed keyword or enables a shell")
        timeout = _keyword(kill, "timeout")
        if not (isinstance(timeout, ast.Constant) and isinstance(timeout.value, int | float)):
            problems.append("taskkill run needs a constant timeout")
        if not _is_const(_keyword(kill, "check"), False):
            problems.append("taskkill run must use check=False")
        assigned = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Assign)
            and scope[id(n)] == "_kill_tree"
            and any(isinstance(t, ast.Name) and t.id == "taskkill" for t in n.targets)
        ]
        joined = assigned[0].value if len(assigned) == 1 else None
        if not (
            isinstance(joined, ast.Call)
            and ast.unparse(joined.func) == "os.path.join"
            and len(joined.args) == 3
            and _is_const(joined.args[1], "System32")
            and _is_const(joined.args[2], "taskkill.exe")
        ):
            problems.append("taskkill must be the absolute System32 taskkill.exe")

    callers: dict[str, set[str]] = {"_run_bounded": set(), "_invoke": set()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in callers:
                callers[node.func.id].add(scope[id(node)])
    if callers["_run_bounded"] != {"_invoke"} or callers["_invoke"] != {"run_snapshot", "run_view"}:
        problems.append(f"unreviewed callers of the bounded runner: {callers}")

    snapshot_calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "_invoke"
        and scope[id(n)] == "run_snapshot"
    ]
    first = snapshot_calls[0].args[0] if len(snapshot_calls) == 1 else None
    if not (
        isinstance(first, ast.List)
        and len(first.elts) >= 3
        and isinstance(first.elts[0], ast.Name)
        and first.elts[0].id == "executable"
        and _is_const(first.elts[1], "snapshot")
        and _is_const(first.elts[2], "--json")
    ):
        problems.append("the snapshot argument array is not the reviewed fixed array")

    view_argv = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and scope[id(n)] == "run_view"
        and any(isinstance(t, ast.Name) and t.id == "argv" for t in n.targets)
    ]
    reviewed = '[executable, *_VIEW_KINDS[kind][0], "--json", "--max-courses", str(max_courses)]'
    if len(view_argv) != 1 or ast.unparse(view_argv[0].value) != ast.unparse(
        ast.parse(reviewed).body[0].value  # type: ignore[attr-defined]
    ):
        problems.append("the view argument array is not the reviewed fixed array")

    tables = [
        n
        for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "_VIEW_KINDS" for t in n.targets)
    ]
    try:
        table = ast.literal_eval(tables[0].value)
        table_ok = all(
            isinstance(k, str) and all(isinstance(w, str) and w.isalpha() for w in v[0])
            for k, v in table.items()
        )
    except (IndexError, ValueError, TypeError):
        table_ok = False
    if not table_ok:
        problems.append("_VIEW_KINDS must be a literal table of fixed command words")
    return problems


def _agent_source() -> str:
    return (SRC / "agent_integration.py").read_text(encoding="utf-8")


def test_the_adapter_never_uses_a_shell_and_its_process_management_is_the_reviewed_set() -> None:
    assert audit_agent_subprocess_use(_agent_source()) == []


def _replaced(old: str, new: str) -> str:
    source = _agent_source()
    assert source.count(old) == 1, f"the mutation anchor must exist exactly once: {old!r}"
    return source.replace(old, new)


def _appended(code: str) -> str:
    return _agent_source() + "\n\n" + code + "\n"


_INJECTIONS = {
    "shell enabled on Popen": lambda: _replaced("shell=False,", "shell=True,"),
    "env passed to Popen": lambda: _replaced("shell=False,", 'shell=False, env={"X": "1"},'),
    "Popen command rebuilt": lambda: _replaced(
        "        argv,\n        stdin=", '        ["cmd.exe", "/c", *argv],\n        stdin='
    ),
    "Popen stdin inherited": lambda: _replaced(
        "stdin=subprocess.DEVNULL,\n        stdout=subprocess.PIPE", "stdout=subprocess.PIPE"
    ),
    "taskkill gets an extra argument": lambda: _replaced(
        '"/T", "/F"]', '"/T", "/F", "/S", "remote-host"]'
    ),
    "taskkill replaced by another program": lambda: _replaced(
        '[taskkill, "/PID"', '["powershell.exe", "/PID"'
    ),
    "taskkill path points at another program": lambda: _replaced(
        '"System32", "taskkill.exe"', '"System32", "powershell.exe"'
    ),
    "taskkill timeout removed": lambda: _replaced("timeout=10,\n", ""),
    "new subprocess.run elsewhere": lambda: _appended(
        'def sneaky() -> None:\n    subprocess.run(["calc.exe"])'
    ),
    "new Popen elsewhere": lambda: _appended(
        'def sneaky() -> None:\n    subprocess.Popen(["calc.exe"])'
    ),
    "check_output added": lambda: _appended(
        'def sneaky() -> None:\n    subprocess.check_output(["calc.exe"])'
    ),
    "shell string via call": lambda: _appended(
        'def sneaky() -> None:\n    subprocess.call("calc", shell=True)'
    ),
    "aliased launcher": lambda: _appended("launch = subprocess.run"),
    "getattr indirection": lambda: _appended(
        'def sneaky() -> None:\n    getattr(subprocess, "run")(["calc.exe"])'
    ),
    "module passed as a value": lambda: _appended("handle = subprocess"),
    "from-import of run": lambda: _appended("from subprocess import run"),
    "aliased module import": lambda: _appended("import subprocess as sp"),
    "snapshot command changed": lambda: _replaced('"snapshot", "--json"', '"calendar", "--json"'),
    "view command prefix changed": lambda: _replaced("[executable, *_VIEW_KINDS", "[*_VIEW_KINDS"),
    "extra caller of the runner": lambda: _appended(
        'def sneaky() -> None:\n    _invoke(["x"], 1, 1)'
    ),
}


@pytest.mark.parametrize("label", sorted(_INJECTIONS))
def test_injected_unsafe_process_launches_are_still_detected(label: str) -> None:
    assert audit_agent_subprocess_use(_INJECTIONS[label]()) != [], label


@pytest.mark.parametrize(
    "extra",
    [
        "import importlib\nimportlib.import_module('subprocess')\n",
        "import asyncio\nasyncio.create_subprocess_exec\n",
        "import asyncio\nasyncio.create_subprocess_shell\n",
        "import os\nos.execvp\n",
        "import multiprocessing\n",
        'import os\nos.system("x")\n',
        'import subprocess\nsubprocess.run(["x"])\n',
        "from os import system\n",
        "import webbrowser\n",
    ],
)
def test_a_launcher_in_any_other_module_fails_the_module_inventory(extra: str) -> None:
    sources = _package_sources()
    sources["cli.py"] += "\n" + extra
    assert launcher_users(sources) != {"agent_integration.py": {"subprocess"}}


@pytest.mark.parametrize(
    "extra", ['import os\nos.system("x")\n', "from os import system\n", "import webbrowser\n"]
)
def test_an_additional_launcher_in_the_adapter_module_fails_the_module_inventory(
    extra: str,
) -> None:
    sources = _package_sources()
    sources["agent_integration.py"] += "\n" + extra
    assert launcher_users(sources) != {"agent_integration.py": {"subprocess"}}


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
