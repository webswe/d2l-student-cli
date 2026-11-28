"""Optional, privacy-safe subprocess adapter for snapshot JSON consumers."""

from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import threading
from typing import Any

DEFAULT_MAX_OUTPUT_BYTES = 8 * 1024 * 1024
_VIEW_KINDS = {
    "grades_overview": (("grades", "overview"), "grades"),
    "assignments_dashboard": (("assignments", "dashboard"), "assignments"),
    "announcements_overview": (("announcements", "overview"), "announcements"),
    "student_overview": (("student", "overview"), None),
}


class AgentSnapshotError(Exception):
    """Fixed failure code; never includes stdout, stderr, or student records."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def decode_snapshot_process(exit_code: int, stdout: str) -> dict[str, Any]:
    """Validate the minimum v1 envelope before an agent uses any records."""
    if not isinstance(stdout, str):
        raise AgentSnapshotError("malformed_json")
    if not stdout.strip():
        raise AgentSnapshotError("command_failed" if exit_code else "malformed_json")
    try:
        document = json.loads(stdout)
    except (ValueError, TypeError):
        raise AgentSnapshotError("malformed_json") from None
    if not isinstance(document, dict):
        raise AgentSnapshotError("malformed_json")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise AgentSnapshotError("unsupported_schema")
    if exit_code not in (0, 1):
        raise AgentSnapshotError("command_failed")
    courses = document.get("courses")
    requested = document.get("requested_sources")
    if (
        not isinstance(courses, list)
        or not isinstance(requested, list)
        or not requested
        or any(source not in ("assignments", "grades", "announcements") for source in requested)
        or type(document.get("partial")) is not bool
    ):
        raise AgentSnapshotError("invalid_envelope")
    failed = False
    for course in courses:
        if not isinstance(course, dict) or not isinstance(course.get("sources"), dict):
            raise AgentSnapshotError("invalid_envelope")
        for source in requested:
            state = course["sources"].get(source)
            if not isinstance(state, dict) or state.get("status") not in ("success", "failed"):
                raise AgentSnapshotError("invalid_envelope")
            failed |= state["status"] == "failed"
        for name in ("assignments", "grade_items", "announcements"):
            if not isinstance(course.get(name), list):
                raise AgentSnapshotError("invalid_envelope")
    if failed != document["partial"]:
        raise AgentSnapshotError("invalid_envelope")
    if exit_code == 1 and not failed:
        raise AgentSnapshotError("command_failed")
    return document


def _run_bounded(argv: list[str], timeout: float, max_bytes: int) -> tuple[int, bytes]:
    """Run ``argv`` without a shell, bounding wall time and captured stdout.

    stderr is discarded (never captured) so it cannot leak records or fill a pipe, and stdin is
    closed. The child is killed when stdout exceeds ``max_bytes`` or the timeout elapses.
    """
    process = subprocess.Popen(  # noqa: S603 - fixed argument array, no shell
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        shell=False,
        start_new_session=os.name != "nt",  # own process group so the tree can be signalled
    )
    chunks: list[bytes] = []
    state = {"total": 0, "exceeded": False}
    stream = process.stdout
    assert stream is not None

    def drain() -> None:
        while True:
            data = stream.read(65536)
            if not data:
                return
            state["total"] += len(data)
            if state["total"] > max_bytes:
                state["exceeded"] = True
                _kill_tree(process)
                return
            chunks.append(data)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(process)
        process.wait()
        reader.join(_REAP_SECONDS)
        raise
    reader.join(_REAP_SECONDS)
    if reader.is_alive():
        # The child exited but a descendant still holds the pipe open: never return a
        # possibly truncated result as success.
        _kill_tree(process)
        raise subprocess.TimeoutExpired(argv, timeout)
    if state["exceeded"]:
        raise AgentSnapshotError("output_too_large")
    return process.returncode, b"".join(chunks)


_REAP_SECONDS = 2.0


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    """Best-effort termination of the child and its descendants.

    Windows: ``taskkill /T /F`` walks descendants that are still linked to the child. POSIX:
    the child leads its own session, so its process group is signalled. This is *not* a
    sandbox: a descendant that already detached from the tree, or one that has been
    re-parented, is not guaranteed to be terminated.
    """
    if os.name == "nt":
        taskkill = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe"
        )
        try:
            subprocess.run(  # noqa: S603 - fixed arguments, absolute system path
                [taskkill, "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)  # type: ignore[attr-defined, unused-ignore]
        except OSError:
            pass
    try:
        process.kill()
    except OSError:
        pass


def _invoke(argv: list[str], timeout_seconds: float, max_output_bytes: int) -> tuple[int, str]:
    try:
        code, raw = _run_bounded(argv, timeout_seconds, max_output_bytes)
    except subprocess.TimeoutExpired:
        raise AgentSnapshotError("timeout") from None
    except AgentSnapshotError:
        raise
    except OSError:
        raise AgentSnapshotError("command_unavailable") from None
    except Exception:
        raise AgentSnapshotError("command_failed") from None
    try:
        return code, raw.decode("utf-8")
    except UnicodeDecodeError:
        raise AgentSnapshotError("malformed_json") from None


def _check_bounds(timeout_seconds: float, max_output_bytes: int) -> None:
    if (
        not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
        or not 1 <= max_output_bytes <= 64 * 1024 * 1024
    ):
        raise ValueError("invalid snapshot subprocess bound")


def run_snapshot(
    *,
    executable: str = "d2l",
    max_courses: int = 10,
    timeout_seconds: float = 120,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> dict[str, Any]:
    """Run only the bounded snapshot CLI; authentication remains manual."""
    _check_bounds(timeout_seconds, max_output_bytes)
    if not 1 <= max_courses <= 20:
        raise ValueError("invalid snapshot subprocess bound")
    code, text = _invoke(
        [executable, "snapshot", "--json", "--max-courses", str(max_courses)],
        timeout_seconds,
        max_output_bytes,
    )
    return decode_snapshot_process(code, text)


def decode_view_process(kind: str, exit_code: int, stdout: str) -> dict[str, Any]:
    """Validate a cross-course view envelope (schema v1) before any record is used.

    A failed read must be explicit: ``partial`` must be exactly the presence of a failed
    course source, so a success-shaped result can never hide a failure, and a null count can
    only accompany a failed source.
    """
    if kind not in _VIEW_KINDS:
        raise ValueError("unsupported view kind")
    if not isinstance(stdout, str) or not stdout.strip():
        raise AgentSnapshotError(
            "command_failed" if exit_code and isinstance(stdout, str) else "malformed_json"
        )
    try:
        document = json.loads(stdout)
    except (ValueError, TypeError):
        raise AgentSnapshotError("malformed_json") from None
    if not isinstance(document, dict):
        raise AgentSnapshotError("malformed_json")
    if type(document.get("schema_version")) is not int or document["schema_version"] != 1:
        raise AgentSnapshotError("unsupported_schema")
    if exit_code not in (0, 1):
        raise AgentSnapshotError("command_failed")
    if document.get("kind") != kind or type(document.get("partial")) is not bool:
        raise AgentSnapshotError("invalid_envelope")
    if document.get("provider_totals_verified") is not False:
        raise AgentSnapshotError("invalid_envelope")
    courses = document.get("courses")
    if not isinstance(courses, list):
        raise AgentSnapshotError("invalid_envelope")
    failed = False
    for course in courses:
        if not isinstance(course, dict) or not isinstance(course.get("course"), dict):
            raise AgentSnapshotError("invalid_envelope")
        sources = course.get("sources")
        states = (
            [sources.get(n) for n in ("assignments", "grades", "announcements")]
            if isinstance(sources, dict)
            else [course.get("source")]
        )
        for state in states:
            if not isinstance(state, dict) or state.get("status") not in ("success", "failed"):
                raise AgentSnapshotError("invalid_envelope")
            failed |= state["status"] == "failed"
    if failed != document["partial"]:
        raise AgentSnapshotError("invalid_envelope")
    if exit_code == 1 and not (failed and courses and _all_failed(courses)):
        raise AgentSnapshotError("command_failed")
    return document


def _all_failed(courses: list[dict[str, Any]]) -> bool:
    for course in courses:
        sources = course.get("sources")
        states = list(sources.values()) if isinstance(sources, dict) else [course["source"]]
        if any(state.get("status") != "failed" for state in states):
            return False
    return True


def run_view(
    kind: str,
    *,
    executable: str = "d2l",
    max_courses: int = 10,
    courses: tuple[str, ...] = (),
    timeout_seconds: float = 120,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> dict[str, Any]:
    """Run one cross-course view command as a fixed argument array and validate its JSON."""
    if kind not in _VIEW_KINDS:
        raise ValueError("unsupported view kind")
    _check_bounds(timeout_seconds, max_output_bytes)
    if not 1 <= max_courses <= 20 or len(courses) > 20:
        raise ValueError("invalid snapshot subprocess bound")
    if any(
        not isinstance(c, str)
        or not c.strip()
        or len(c) > 200
        or c.startswith("-")
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in c)
        for c in courses
    ):
        raise ValueError("invalid snapshot subprocess bound")
    argv = [executable, *_VIEW_KINDS[kind][0], "--json", "--max-courses", str(max_courses)]
    for query in courses:
        argv += ["--course", query]
    code, text = _invoke(argv, timeout_seconds, max_output_bytes)
    return decode_view_process(kind, code, text)
