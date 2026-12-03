"""Verify the checked-in fictional demo against an explicitly named installed d2l executable.

No provider command is invoked. Inputs are named by --demo-dir; outputs go only
to a temporary directory. The subprocess environment uses a null keyring.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from acceptance_smoke import Smoke

FILES = (
    "previous.json",
    "current.json",
    "board-v1.json",
    "board-v2.json",
    "board-v3.json",
    "board-v4.json",
)
PRIVATE_GRADE = "FICTIONAL 8/10"
PRIVATE_NOTE = "FICTIONAL PERSONAL NOTE"
PRIVATE_BODY = "FICTIONAL ANNOUNCEMENT BODY"


def _json(stdout: str) -> dict[str, Any]:
    try:
        value = json.loads(stdout)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--demo-dir", required=True, type=Path)
    args = parser.parse_args()
    if not args.executable.is_file() or any(not (args.demo_dir / name).is_file() for name in FILES):
        print("error: named executable or fictional demo file is missing")
        return 2
    executable = args.executable.resolve()
    demo = args.demo_dir.resolve()
    before = {name: hashlib.sha256((demo / name).read_bytes()).hexdigest() for name in FILES}
    with tempfile.TemporaryDirectory(prefix="d2l-fictional-demo-") as directory:
        work = Path(directory)
        smoke = Smoke([str(executable)], work)
        old, current = str(demo / "previous.json"), str(demo / "current.json")
        boards = [str(demo / f"board-v{number}.json") for number in range(1, 5)]

        inspected = smoke.run("snapshot", "inspect", current, "--json")
        smoke.check("fictional snapshot inspection", inspected.returncode == 0)
        review = smoke.run("student", "review", current, "--json")
        smoke.check(
            "academic review hides sample grade and announcement body",
            review.returncode == 0
            and PRIVATE_GRADE not in review.stdout
            and PRIVATE_BODY not in review.stdout,
        )
        opted = smoke.run("student", "review", current, "--show-grades", "--json")
        smoke.check(
            "sample grade is visible only after opt-in",
            opted.returncode == 0 and PRIVATE_GRADE in opted.stdout,
        )
        compared = smoke.run("snapshot", "compare", old, current, "--json")
        comparison = _json(compared.stdout)
        smoke.check(
            "historical comparison preserves observations and incomplete sources",
            compared.returncode == 0
            and comparison.get("summary", {}).get("changed", 0) >= 2
            and "source_failed" in compared.stdout,
        )
        history = smoke.run("study", "history", *boards, "--json")
        smoke.check(
            "four supplied board revisions form a verified chain",
            history.returncode == 0
            and _json(history.stdout).get("status") == "verified_supplied_chain",
        )
        revised = smoke.run("study", "compare", boards[2], boards[3], "--json")
        smoke.check(
            "manual revision comparison hides note contents",
            revised.returncode == 0 and PRIVATE_NOTE not in revised.stdout,
        )
        workspace = smoke.run(
            "student", "workspace", current, "--board", boards[3], "--previous", old, "--json"
        )
        payload = _json(workspace.stdout)
        smoke.check(
            "workspace combines three courses, a failed read and a manual board",
            workspace.returncode == 0
            and payload.get("snapshot", {}).get("saved_course_count") == 3
            and payload.get("totals", {}).get("assignments", {}).get("failed") == 1
            and payload.get("totals", {}).get("announcements", {}).get("observed") == 2
            and payload.get("board", {}).get("counts", {}).get("total_actions") == 3,
        )
        smoke.check(
            "workspace hides private sample values and unverified origin",
            PRIVATE_GRADE not in workspace.stdout
            and PRIVATE_NOTE not in workspace.stdout
            and PRIVATE_BODY not in workspace.stdout
            and payload.get("snapshot_origin_verified") is False,
        )
        plan = smoke.run("study", "plan", boards[3], "--json")
        planning = _json(plan.stdout)
        smoke.check(
            "plan labels manual progress and hides the note",
            plan.returncode == 0
            and planning.get("counts", {}).get("personal_planning_progress_percent") == 33.3
            and planning.get("provider_progress_verified") is False
            and PRIVATE_NOTE not in plan.stdout,
        )
        shown = smoke.run("study", "plan", boards[3], "--show-notes", "--json")
        smoke.check(
            "personal note needs explicit opt-in",
            shown.returncode == 0 and PRIVATE_NOTE in shown.stdout,
        )
        board5, board6 = work / "board-v5.json", work / "board-v6.json"
        added = smoke.run(
            "study",
            "add",
            boards[3],
            "Fictional practice questions",
            "--priority",
            "high",
            "--target-date",
            "2027-02-22",
            "--output",
            str(board5),
        )
        smoke.check(
            "student creates a new personal revision", added.returncode == 0 and board5.is_file()
        )
        new_id = (
            json.loads(board5.read_text(encoding="utf-8"))["actions"][-1]["id"]
            if board5.is_file()
            else "missing-action"
        )
        found = smoke.run("study", "find", str(board5), "--query", "Fictional practice questions")
        smoke.check(
            "student finds the new action UUID", found.returncode == 0 and new_id in found.stdout
        )
        updated = smoke.run(
            "study",
            "update",
            str(board5),
            "--task",
            new_id,
            "--state",
            "in_progress",
            "--output",
            str(board6),
        )
        smoke.check(
            "student marks the action in progress in another new revision",
            updated.returncode == 0 and board6.is_file(),
        )
        text_report = smoke.run("study", "plan", boards[3])
        smoke.check(
            "text planning report",
            text_report.returncode == 0 and "Personal planning" in text_report.stdout,
        )
        text_path, markdown_path, json_path = (
            work / "plan.txt",
            work / "workspace.md",
            work / "workspace.json",
        )
        text_export = smoke.run(
            "study", "plan", boards[3], "--format", "text", "--output", str(text_path)
        )
        smoke.check(
            "explicit text export",
            text_export.returncode == 0
            and text_path.is_file()
            and "Personal planning" in text_path.read_text(encoding="utf-8"),
        )
        markdown = smoke.run(
            "student",
            "workspace",
            current,
            "--board",
            boards[3],
            "--format",
            "markdown",
            "--output",
            str(markdown_path),
        )
        smoke.check(
            "explicit Markdown export",
            markdown.returncode == 0
            and markdown_path.is_file()
            and PRIVATE_GRADE not in markdown_path.read_text(encoding="utf-8"),
        )
        machine = smoke.run(
            "student",
            "workspace",
            current,
            "--board",
            boards[3],
            "--json",
            "--output",
            str(json_path),
        )
        smoke.check(
            "explicit versioned JSON export",
            machine.returncode == 0
            and json_path.is_file()
            and _json(json_path.read_text(encoding="utf-8")).get("kind") == "student_workspace",
        )
        collision = smoke.run(
            "student",
            "workspace",
            current,
            "--board",
            boards[3],
            "--format",
            "markdown",
            "--output",
            str(markdown_path),
        )
        smoke.check("existing export is never overwritten", collision.returncode == 2)
        missing = smoke.run("student", "workspace", str(work / "missing.json"))
        smoke.check(
            "missing input gets path-free failure",
            missing.returncode == 1 and str(work) not in missing.stderr,
        )
        smoke.check(
            "demo source files stay unchanged",
            before
            == {name: hashlib.sha256((demo / name).read_bytes()).hexdigest() for name in FILES},
        )
    if smoke.failures:
        print(f"{len(smoke.failures)} fictional demo check(s) failed")
        return 1
    print("fictional demo passed; no provider compatibility or human usability is implied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
