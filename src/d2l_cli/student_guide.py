"""Inert command templates for the existing student CLI workflows."""

from __future__ import annotations

from typing import Any

_GUIDES: dict[str, tuple[str, ...]] = {
    "getting-started": (
        "d2l setup",
        "d2l auth login",
        "d2l snapshot --json --output CURRENT.json",
        "d2l student workspace CURRENT.json",
        "d2l student packet CURRENT.json",
        "d2l study create CURRENT.json --output BOARD-v1.json",
    ),
    "snapshots": (
        "d2l auth login",
        "d2l snapshot --json --output CURRENT.json",
        "d2l snapshot inspect CURRENT.json",
        "d2l snapshot compare PREVIOUS.json CURRENT.json",
    ),
    "academic-review": (
        "d2l student workspace CURRENT.json --previous PREVIOUS.json",
        "d2l student review CURRENT.json",
        "d2l student packet CURRENT.json",
    ),
    "study-board": (
        "d2l study create CURRENT.json --output BOARD-v1.json",
        "d2l study show BOARD-v1.json --hide-notes",
        'd2l study add BOARD-v1.json "Review notes" --output BOARD-v2.json',
        'd2l study find BOARD-v2.json --query "Review notes"',
        "d2l study update BOARD-v2.json --task ACTION-UUID "
        "--state in_progress --output BOARD-v3.json",
        "d2l study plan BOARD-v3.json",
    ),
    "revisions": (
        "d2l study history BOARD-v1.json BOARD-v2.json BOARD-v3.json",
        "d2l study compare BOARD-v2.json BOARD-v3.json",
        "d2l study batch BOARD-v3.json CHANGES.json --output BOARD-v4.json",
        "d2l study restore BOARD-v4.json BOARD-v2.json --output BOARD-v5.json",
    ),
    "exports": (
        "d2l student workspace CURRENT.json --format markdown --output WORKSPACE.md",
        "d2l study plan BOARD.json --format markdown --output PLAN.md",
    ),
}


def guide_json(topic: str = "getting-started") -> dict[str, Any]:
    if topic not in _GUIDES:
        raise ValueError("unknown_guide_topic")
    return {
        "kind": "student_guided_workflow",
        "schema_version": 1,
        "offline": True,
        "topic": topic,
        "topics": list(_GUIDES),
        "command_templates": list(_GUIDES[topic]),
        "notes": [
            "Templates are inert; choose explicit filenames and run each command yourself.",
            "Setup and all saved-file commands are offline; auth login opens a browser, "
            "and snapshot capture reads Brightspace.",
            "Study board state, priority and target dates are personal planning fields.",
        ],
    }


def render_guide(payload: dict[str, Any], *, markdown: bool = False) -> str:
    lines = [
        "# Student command guide" if markdown else "Student command guide",
        "",
        f"Topic: {payload['topic']}",
        "Available topics: " + ", ".join(payload["topics"]),
        "",
        "Commands to run explicitly:",
    ]
    lines.extend(
        f"{number}. {command}" for number, command in enumerate(payload["command_templates"], 1)
    )
    lines.extend(["", *payload["notes"]])
    return "\n".join(lines) + "\n"
