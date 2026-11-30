"""Explicit, user-run example: print observed record counts from `d2l student overview`.

Run it yourself, in a terminal, after you have signed in with `d2l auth login`:

    uv run python docs/examples/local_student_overview.py

It invokes the installed CLI as a subprocess (fixed argument array, finite timeout, bounded
output). It does not log in, read credentials or cookies, poll, schedule itself, or send
anything over the network. It prints counts only, never grades, titles or announcement text.
If your session has expired it tells you to sign in again; it never tries to do that itself.
"""

from __future__ import annotations

import sys

from d2l_cli.agent_integration import AgentSnapshotError, run_view

MESSAGES = {
    "command_failed": "d2l failed. If your session expired, run `d2l auth login` yourself.",
    "command_unavailable": "The `d2l` command was not found on PATH.",
    "timeout": "d2l did not finish in time.",
}


def main() -> int:
    try:
        view = run_view("student_overview", max_courses=10, timeout_seconds=120)
    except AgentSnapshotError as error:
        print(MESSAGES.get(error.code, f"Unusable result ({error.code})."), file=sys.stderr)
        return 1
    totals = view["totals"]
    print(f"Courses selected: {view['course_count']}")
    print(f"Assignments observed: {totals['observed_assignment_count']}")
    print(f"Grade items observed: {totals['observed_grade_item_count']}")
    print(f"Announcements observed: {totals['observed_announcement_count']}")
    print("Counts are observed records, not provider totals.")
    if view["partial"]:
        print("Some reads failed; these counts are incomplete.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
