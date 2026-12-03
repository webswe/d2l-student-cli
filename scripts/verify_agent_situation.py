"""Check the installed CLI's fictional, offline assistant-facing situation view."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from acceptance_smoke import Smoke


def _json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--demo-dir", required=True, type=Path)
    options = parser.parse_args()
    current = options.demo_dir / "current.json"
    previous = options.demo_dir / "previous.json"
    if not options.executable.is_file() or not current.is_file() or not previous.is_file():
        print("error: named executable or fictional snapshot is missing")
        return 2
    with tempfile.TemporaryDirectory(prefix="d2l-agent-situation-") as raw:
        smoke = Smoke([str(options.executable.resolve())], Path(raw))
        old, new = str(previous.resolve()), str(current.resolve())
        poison = {
            "D2L_CLI_BASE_URL": "https://invalid.example.test",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
        }
        help_result = smoke.run("student", "situation", "--help", extra_env=poison)
        smoke.check(
            "situation command and explicit date flags are discoverable",
            help_result.returncode == 0 and "--due-from" in help_result.stdout,
        )
        report = smoke.run(
            "student", "situation", new, "--previous", old, "--json", extra_env=poison
        )
        payload = _json(report.stdout)
        smoke.check(
            "saved situation is available without provider access",
            report.returncode == 0
            and payload.get("offline") is True
            and payload.get("kind") == "student_academic_situation",
        )
        smoke.check(
            "three fictional courses are grounded",
            payload.get("snapshot", {}).get("saved_course_count") == 3
            and len(payload.get("sources", [])) == 3,
        )
        smoke.check(
            "failed and successful empty reads remain distinct",
            any(
                s["sources"]["assignments"]["status"] == "failed"
                for s in payload.get("sources", [])
            )
            and any(
                s["sources"]["assignments"]["status"] == "success"
                and s["sources"]["assignments"]["observed_count"] == 0
                for s in payload.get("sources", [])
            ),
        )
        smoke.check(
            "grade and announcement body values stay hidden",
            "FICTIONAL 8/10" not in report.stdout
            and "FICTIONAL ANNOUNCEMENT BODY" not in report.stdout,
        )
        change = payload.get("comparison") or {}
        smoke.check(
            "observed changes carry bounded stable identifiers",
            change.get("event_count", 0) > 0
            and all(len(event["observation_id"]) == 64 for event in change.get("events", [])),
        )
        again = smoke.run(
            "student", "situation", new, "--previous", old, "--json", extra_env=poison
        )
        smoke.check("repeated observations are deterministic", report.stdout == again.stdout)
        today = smoke.run(
            "student",
            "situation",
            new,
            "--due-from",
            "2027-02-12",
            "--due-to",
            "2027-02-12",
            "--json",
            extra_env=poison,
        )
        due = _json(today.stdout).get("records", {}).get("assignments", {})
        smoke.check(
            "explicit calendar-day filter selects the displayed deadline",
            today.returncode == 0
            and due.get("matching_count") == 1
            and due.get("items", [{}])[0].get("displayed_calendar_date") == "2027-02-12",
        )
        grade = smoke.run("student", "situation", new, "--show-grades", "--json", extra_env=poison)
        smoke.check(
            "displayed grade strings require opt-in",
            grade.returncode == 0 and "FICTIONAL 8/10" in grade.stdout,
        )
        bad = smoke.run(
            "student", "situation", new, "--due-from", "2027-02-30", "--json", extra_env=poison
        )
        smoke.check(
            "invalid date leaves JSON stdout empty with a fixed error",
            bad.returncode == 1
            and not bad.stdout
            and "invalid_date_range" in bad.stderr
            and new not in bad.stderr,
        )
        if smoke.failures:
            print(f"{len(smoke.failures)} agent situation check(s) failed")
            return 1
    print("agent situation acceptance passed; no Haviland or provider acceptance is implied")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
