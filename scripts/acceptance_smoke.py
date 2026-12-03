"""Offline student-workflow smoke test for an *installed* ``d2l`` executable.

Usage: python scripts/acceptance_smoke.py --executable PATH_TO_d2l [--executable-arg ARG ...]

Runs only commands that never log in and never touch the network, against fictional files in a
temporary directory, with a scrubbed environment and a null keyring (so any credential access would
fail loudly rather than reach a real store). It proves the installed console script, setup guidance,
diagnostics, local snapshot comparison and agent-skill preview behave; it proves nothing about
Brightspace compatibility, and it never simulates a successful login.

Exit status 0 means every check passed; output names checks only and never prints file contents.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 60
MAX_CAPTURE = 2_000_000


def _source(status: str = "success") -> dict[str, object]:
    return {
        "status": status,
        "completeness": "unknown",
        "error_code": None,
        "observed_row_count": None,
        "page_size_ceiling": None,
    }


def _snapshot(due: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "generated_at": "2026-01-01T00:00:00+00:00",
        "requested_sources": ["assignments", "grades", "announcements"],
        "successful_sources": [],
        "partial": False,
        "service_calls": 4,
        "http_request_count": None,
        "courses": [
            {
                "course": {"id": "1", "code": "FIC100", "name": "Fictional Course"},
                "sources": {
                    "assignments": _source(),
                    "grades": _source(),
                    "announcements": _source(),
                },
                "assignments": [
                    {
                        "id": "10",
                        "course_id": "1",
                        "name": "Fictional Essay",
                        "submission_status": None,
                        "score": None,
                        "due_date": due,
                    }
                ],
                "grade_items": [],
                "announcements": [],
            }
        ],
    }


# The few variables a Windows process needs to start. SYSTEMDRIVE and WINDIR matter: without
# SYSTEMDRIVE the Microsoft Store build of Python creates a folder literally named "%SystemDrive%"
# in the current directory. None of these carries a credential, a profile path or a user name.
_KEEP = frozenset({"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "TEMP", "TMP"})


def _env() -> dict[str, str]:
    keep = {k: v for k, v in os.environ.items() if k.upper() in _KEEP}
    keep["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"
    keep["PYTHONIOENCODING"] = "utf-8"
    return keep


class Smoke:
    def __init__(self, argv_prefix: list[str], workdir: Path) -> None:
        self.argv_prefix = argv_prefix
        self.workdir = workdir
        self.failures: list[str] = []

    def run(
        self, *args: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        environment = _env()
        environment.update(extra_env or {})
        return subprocess.run(  # noqa: S603 - fixed argv for a user-chosen local executable
            [*self.argv_prefix, *args],
            cwd=self.workdir,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )

    def check(self, name: str, ok: bool) -> None:
        print(("PASS " if ok else "FAIL ") + name)
        if not ok:
            self.failures.append(name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True, help="Path to the installed d2l script.")
    parser.add_argument("--executable-arg", action="append", default=[], help="Leading argument.")
    options = parser.parse_args(argv)
    executable = Path(options.executable)
    if not executable.is_file():
        print("error: --executable is not a file")
        return 2

    with tempfile.TemporaryDirectory(prefix="d2l-acceptance-") as raw:
        work = Path(raw)
        smoke = Smoke([str(executable), *options.executable_arg], work)
        old, new, partial = work / "old.json", work / "new.json", work / "partial.json"
        older_snapshot = _snapshot("2026-02-01T09:00:00")
        older_course = older_snapshot["courses"][0]
        older_course["grade_items"] = [
            {
                "course_id": "1",
                "label": "Fictional quiz",
                "displayed_grade": "PRIVATE GRADE",
                "displayed_points": "8",
                "displayed_weight": None,
            }
        ]
        older_course["announcements"] = [
            {
                "course_id": "1",
                "announcement_id": "1",
                "title": "Fictional update",
                "body": "PRIVATE ANNOUNCEMENT",
            }
        ]
        old.write_text(json.dumps(older_snapshot), encoding="utf-8")
        newer_snapshot = copy.deepcopy(older_snapshot)
        newer_snapshot["courses"][0]["assignments"][0]["due_date"] = "2026-02-03T09:00:00"
        newer_snapshot["generated_at"] = "2026-01-02T00:00:00+00:00"
        new.write_text(json.dumps(newer_snapshot), encoding="utf-8")
        partial_snapshot = copy.deepcopy(newer_snapshot)
        partial_snapshot["generated_at"] = "2026-01-03T00:00:00+00:00"
        partial_snapshot["partial"] = True
        partial_snapshot["courses"][0]["sources"]["assignments"] = {
            **_source("failed"),
            "error_code": "synthetic_read_failure",
        }
        partial_snapshot["courses"][0]["assignments"] = []
        partial.write_text(json.dumps(partial_snapshot), encoding="utf-8")
        malformed = work / "malformed.json"
        malformed.write_text("{bad", encoding="utf-8")
        utf16 = work / "utf16.json"
        utf16.write_bytes(json.dumps(_snapshot("x")).encode("utf-16"))
        evidence = work / "evidence.json"
        evidence.write_text(
            json.dumps({"schema_version": 1, "kind": "compatibility_evidence", "records": []}),
            encoding="utf-8",
        )
        before = sorted(p.name for p in work.iterdir())

        r = smoke.run("--version")
        banner = r.stdout.strip().split()
        smoke.check(
            "--version prints a real installed version, never 'unknown'",
            r.returncode == 0
            and len(banner) == 2
            and banner[0] == "d2l-cli"
            and re.fullmatch(r"\d+\.\d+\.\d+\S*", banner[1]) is not None,
        )
        alias = executable.with_name("d2l-student" + executable.suffix)
        if executable.stem == "d2l" and alias.is_file():
            alias_run = subprocess.run(  # noqa: S603 - fixed argv for a local console script
                [str(alias), "--version"],
                cwd=work,
                env=_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
            )
            smoke.check(
                "d2l-student reports the same version as d2l",
                alias_run.returncode == 0 and alias_run.stdout == r.stdout,
            )
        r = smoke.run("--help")
        smoke.check("--help works", r.returncode == 0 and "diagnostics" in r.stdout)
        for group in ("auth", "courses", "snapshot", "student", "study", "guide"):
            help_result = smoke.run(group, "--help")
            smoke.check(f"{group} help works", help_result.returncode == 0)
        r = smoke.run("setup")
        smoke.check(
            "setup guidance is offline and mentions manual login",
            r.returncode == 0 and "auth login" in r.stdout,
        )
        r = smoke.run("diagnostics", "--json")
        try:
            report = json.loads(r.stdout)
        except ValueError:
            report = {}
        smoke.check(
            "diagnostics is local-only and performs no provider verification",
            r.returncode == 0
            and report.get("provider_verification") == "not_performed"
            and report.get("session_presence") == "not_checked",
        )
        r = smoke.run("snapshot", "compare", str(old), str(new), "--json")
        try:
            result = json.loads(r.stdout)
        except ValueError:
            result = {}
        smoke.check(
            "snapshot compare reports the changed due date offline",
            r.returncode == 0 and result.get("summary", {}).get("changed") == 1,
        )
        r = smoke.run("snapshot", "inspect", str(old), "--json")
        smoke.check(
            "snapshot inspection is offline and hides private announcement bodies",
            r.returncode == 0 and "PRIVATE ANNOUNCEMENT" not in r.stdout,
        )
        r = smoke.run("student", "review", str(old), "--json")
        smoke.check(
            "academic review hides grade values and announcement bodies by default",
            r.returncode == 0
            and "PRIVATE GRADE" not in r.stdout
            and "PRIVATE ANNOUNCEMENT" not in r.stdout,
        )
        r = smoke.run("student", "review", str(old), "--show-grades", "--json")
        smoke.check(
            "academic review shows grade values only by explicit opt-in",
            r.returncode == 0 and "PRIVATE GRADE" in r.stdout,
        )
        r = smoke.run("student", "workflow", str(partial), "--json")
        smoke.check(
            "partial source readiness preserves the failed assignment state",
            r.returncode == 0 and '"failed"' in r.stdout,
        )
        r = smoke.run("student", "workspace", str(old), "--json")
        try:
            workspace = json.loads(r.stdout)
        except ValueError:
            workspace = {}
        smoke.check(
            "installed wheel opens snapshot-only offline workspace",
            r.returncode == 0
            and workspace.get("kind") == "student_workspace"
            and workspace.get("board") is None,
        )
        r = smoke.run("student", "workspace", str(partial), "--json")
        smoke.check(
            "workspace preserves failed source evidence",
            r.returncode == 0 and '"failed"' in r.stdout,
        )
        r = smoke.run("guide", "getting-started", "--json")
        try:
            guide = json.loads(r.stdout)
        except ValueError:
            guide = {}
        smoke.check(
            "installed wheel prints inert student command guidance",
            r.returncode == 0 and guide.get("kind") == "student_guided_workflow",
        )
        smoke.check(
            "getting-started guide orders setup and login before capture",
            guide.get("command_templates", [])[:3]
            == ["d2l setup", "d2l auth login", "d2l snapshot --json --output CURRENT.json"],
        )
        r = smoke.run("guide", "study-board", "--json")
        study_guide = json.loads(r.stdout) if r.returncode == 0 else {}
        templates = study_guide.get("command_templates", [])
        smoke.check(
            "study guide searches the revision containing the new action",
            any("study find BOARD-v2.json" in item for item in templates),
        )
        r = smoke.run("student", "workspace", str(malformed))
        smoke.check(
            "malformed snapshot gets bounded human recovery guidance",
            r.returncode == 1
            and "malformed_json" in r.stderr
            and "hint:" in r.stderr
            and str(work) not in r.stderr,
        )
        r = smoke.run("student", "workspace", str(malformed), "--json")
        smoke.check(
            "JSON failure keeps stdout empty and fixed stderr code",
            r.returncode == 1
            and not r.stdout
            and "malformed_json" in r.stderr
            and "hint:" not in r.stderr,
        )
        r = smoke.run("student", "workspace", str(work / "absent.json"))
        smoke.check(
            "missing snapshot has no path disclosure",
            r.returncode == 1 and str(work) not in r.stderr,
        )
        r = smoke.run("snapshot", "compare", str(utf16), str(new))
        smoke.check(
            "UTF-16 input is refused with a fixed code",
            r.returncode != 0
            and "unsupported_encoding_utf16" in r.stderr
            and str(work) not in r.stderr,
        )
        r = smoke.run("agent", "skill", "generate", "--preview")
        smoke.check(
            "agent skill preview prints and writes nothing",
            r.returncode == 0 and len(r.stdout) > 100,
        )
        r = smoke.run("validate", "inventory", "--json")
        try:
            inventory = json.loads(r.stdout)
        except ValueError:
            inventory = {}
        smoke.check(
            "validate inventory lists 11 features and performs no verification",
            r.returncode == 0
            and len(inventory.get("entries", [])) == 11
            and inventory.get("provider_verification") == "not_performed",
        )
        r = smoke.run("validate", "preflight", "--json")
        try:
            preflight = json.loads(r.stdout)
        except ValueError:
            preflight = {}
        smoke.check(
            "validate preflight assesses nothing and authorizes nothing",
            r.returncode == 0
            and preflight.get("provider_compatibility") == "not_assessed"
            and preflight.get("live_validation_authorized") is False
            and preflight.get("network_activity") == "none",
        )
        r = smoke.run("validate", "report", str(evidence), "--json")
        try:
            evidence_report = json.loads(r.stdout)
        except ValueError:
            evidence_report = {}
        smoke.check(
            "validate report summarizes evidence with no new claims",
            r.returncode == 0
            and evidence_report.get("kind") == "compatibility_report"
            and all(
                f["status"] == "no_new_evidence" for f in evidence_report.get("features", [{}])
            ),
        )
        r = smoke.run("validate", "report", str(utf16), "--json")
        smoke.check(
            "validate report refuses UTF-16 evidence with a fixed code",
            r.returncode != 0 and "unsupported_encoding_utf16" in r.stderr,
        )
        r = smoke.run("grades", "list")
        smoke.check("a missing --course is a usage error (exit 2)", r.returncode == 2)
        with tempfile.TemporaryDirectory(prefix="study-", dir=work) as raw_study:
            study = Path(raw_study)
            board1, board2, board3 = (study / f"board-{n}.json" for n in (1, 2, 3))
            r = smoke.run("study", "create", str(old), "--output", str(board1))
            smoke.check("installed wheel creates an offline personal board", r.returncode == 0)
            r = smoke.run(
                "study",
                "add",
                str(board1),
                "Review fictional notes",
                "--note",
                "My note",
                "--output",
                str(board2),
            )
            smoke.check(
                "installed wheel adds a personal action in a new revision", r.returncode == 0
            )
            if board2.is_file():
                actions = json.loads(board2.read_text(encoding="utf-8"))["actions"]
                task_id = actions[-1]["id"]
                r = smoke.run(
                    "study",
                    "update",
                    str(board2),
                    "--task",
                    task_id,
                    "--state",
                    "done",
                    "--output",
                    str(board3),
                )
                smoke.check("installed wheel updates only manual planning state", r.returncode == 0)
                r = smoke.run("study", "show", str(board3), "--hide-notes", "--json")
                try:
                    shown = json.loads(r.stdout)
                except ValueError:
                    shown = {}
                smoke.check(
                    "installed wheel emits a bounded note-free board report",
                    r.returncode == 0
                    and shown.get("kind") == "student_study_board_report"
                    and "My note" not in r.stdout,
                )
                r = smoke.run("study", "plan", str(board3), "--json")
                try:
                    plan = json.loads(r.stdout)
                except ValueError:
                    plan = {}
                smoke.check(
                    "installed wheel plans manual actions without note values",
                    r.returncode == 0
                    and plan.get("kind") == "student_study_plan"
                    and "My note" not in r.stdout,
                )
                r = smoke.run("study", "plan", str(board3), "--state", "done", "--json")
                filtered = json.loads(r.stdout) if r.returncode == 0 else {}
                smoke.check(
                    "planning filters manual done state and reports progress",
                    r.returncode == 0
                    and filtered.get("matching_actions") == 1
                    and filtered.get("counts", {}).get("personal_planning_progress_percent")
                    == 50.0,
                )
                r = smoke.run(
                    "study",
                    "plan",
                    str(board3),
                    "--target-from",
                    "2027-03-01",
                    "--target-to",
                    "2027-02-01",
                )
                smoke.check(
                    "invalid personal date interval has a fixed error and recovery hint",
                    r.returncode == 1 and "invalid_date_range" in r.stderr and "hint:" in r.stderr,
                )
                r = smoke.run(
                    "student",
                    "workspace",
                    str(new),
                    "--board",
                    str(board3),
                    "--previous",
                    str(old),
                    "--json",
                )
                try:
                    combined = json.loads(r.stdout)
                except ValueError:
                    combined = {}
                smoke.check(
                    "installed wheel combines board and history without provider access",
                    r.returncode == 0
                    and combined.get("board", {}).get("same_origin_verified") is False
                    and combined.get("comparison", {}).get("same_origin_verified") is False
                    and "My note" not in r.stdout,
                )
                r = smoke.run("study", "reconcile", str(board3), str(new), "--json")
                try:
                    compared = json.loads(r.stdout)
                except ValueError:
                    compared = {}
                smoke.check(
                    "installed wheel compares evidence without changing manual state",
                    r.returncode == 0
                    and compared.get("kind") == "student_study_reconciliation"
                    and compared.get("planning_state_changed") is False,
                )
                r = smoke.run("study", "find", str(board3), "--query", "fictional", "--json")
                try:
                    found = json.loads(r.stdout)
                except ValueError:
                    found = {}
                smoke.check(
                    "installed wheel finds stable action IDs without notes",
                    r.returncode == 0
                    and found.get("kind") == "student_study_search"
                    and "My note" not in r.stdout,
                )
                r = smoke.run("study", "history", str(board1), str(board2), str(board3), "--json")
                try:
                    historic = json.loads(r.stdout)
                except ValueError:
                    historic = {}
                smoke.check(
                    "installed wheel verifies explicitly supplied revision links",
                    r.returncode == 0 and historic.get("status") == "verified_supplied_chain",
                )
                r = smoke.run("study", "compare", str(board2), str(board3), "--json")
                try:
                    personal_changes = json.loads(r.stdout)
                except ValueError:
                    personal_changes = {}
                smoke.check(
                    "installed wheel compares personal changes without note values",
                    r.returncode == 0
                    and personal_changes.get("kind") == "student_study_comparison"
                    and "My note" not in r.stdout,
                )
                changes = study / "changes.json"
                changes.write_text(
                    json.dumps(
                        {
                            "kind": "student_study_batch_changes",
                            "schema_version": 1,
                            "operations": [
                                {
                                    "op_id": "priority",
                                    "op": "set",
                                    "task_id": task_id,
                                    "field": "priority",
                                    "value": "high",
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                board4, board5 = study / "board-4.json", study / "board-5.json"
                r = smoke.run("study", "batch", str(board3), str(changes), "--output", str(board4))
                smoke.check("installed wheel batches one new revision", r.returncode == 0)
                r = smoke.run("study", "restore", str(board4), str(board2), "--output", str(board5))
                smoke.check(
                    "installed wheel restores earlier personal state without overwrite",
                    r.returncode == 0 and board5.is_file() and board4.is_file(),
                )
                report_path = study / "workspace.md"
                report_args = (
                    "student",
                    "workspace",
                    str(new),
                    "--board",
                    str(board3),
                    "--format",
                    "markdown",
                    "--output",
                    str(report_path),
                )
                r = smoke.run(*report_args)
                smoke.check(
                    "Markdown report publishes exclusively to an explicit destination",
                    r.returncode == 0
                    and report_path.is_file()
                    and "PRIVATE GRADE" not in report_path.read_text(encoding="utf-8"),
                )
                r = smoke.run(*report_args)
                smoke.check(
                    "report export refuses an existing destination",
                    r.returncode == 2 and report_path.is_file(),
                )
        after = sorted(p.name for p in work.iterdir())
        smoke.check("no command created or modified any file", after == before)

    if smoke.failures:
        print(f"{len(smoke.failures)} check(s) failed")
        return 1
    print("all acceptance checks passed (offline; no provider compatibility is implied)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
