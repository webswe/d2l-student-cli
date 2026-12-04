"""Fictional installed-wheel acceptance for the projected evidence contract."""

from __future__ import annotations

import argparse
import copy
import json
import tempfile
from pathlib import Path
from typing import Any

from acceptance_smoke import Smoke, _snapshot


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", required=True)
    parser.add_argument("--demo-dir", required=True)
    args = parser.parse_args()
    fixture = Path(args.demo_dir) / "projected_academic_evidence.json"
    original = json.loads(fixture.read_text(encoding="utf-8"))
    failures: list[str] = []
    count = 0
    with tempfile.TemporaryDirectory(prefix="d2l-projected-acceptance-") as raw:
        work = Path(raw)
        smoke = Smoke([str(Path(args.executable).resolve())], work)
        current = work / "current.json"
        previous = work / "previous.json"
        current.write_text(json.dumps(original), encoding="utf-8")
        native = work / "native.json"
        native.write_text(json.dumps(_snapshot("2027-02-02T23:59:00")), encoding="utf-8")

        def check(name: str, condition: bool) -> None:
            nonlocal count
            count += 1
            smoke.check(name, condition)
            if not condition:
                failures.append(name)

        def run(*options: str) -> tuple[int, dict[str, Any] | None, str]:
            result = smoke.run("evidence", *options)
            try:
                payload = json.loads(result.stdout) if result.returncode == 0 else None
            except json.JSONDecodeError:
                payload = None
            return result.returncode, payload, result.stderr

        rc, validation, _ = run("validate", str(current), "--json")
        check(
            "projected document validates",
            rc == 0 and validation is not None and validation["valid"],
        )
        native_result = smoke.run("snapshot", "inspect", str(native), "--json")
        check("native snapshot v1 remains supported", native_result.returncode == 0)
        legacy_result = smoke.run("student", "situation", str(current), "--json")
        check(
            "legacy reader rejects projected input",
            legacy_result.returncode == 1 and str(current) not in legacy_result.stderr,
        )
        rc, situation, _ = run("situation", str(current), "--json", "--due-from", "2027-02-01")
        _, full_situation, _ = run("situation", str(current), "--json")
        first = situation["records"]["assignments"]["items"][0]["record"] if situation else {}
        check(
            "displayed deadline retained",
            rc == 0 and first.get("displayed_calendar_date") == "2027-02-02",
        )
        check(
            "submission status unavailable",
            first.get("submission_status", {}).get("state") == "unavailable",
        )
        check("missing score not exposed", first.get("score", {}).get("value") is None)
        check(
            "failed source remains failed",
            situation is not None
            and situation["sources"][0]["sources"]["announcements"]["status"] == "failed",
        )
        check(
            "successful empty remains empty",
            situation is not None
            and situation["sources"][1]["sources"]["assignments"]["observed_count"] == 0,
        )
        rc, found, _ = run(
            "search",
            str(current),
            "--query",
            "task",
            "--kind",
            "assignment",
            "--limit",
            "1",
            "--offset",
            "2",
        )
        check(
            "search sees beyond preview",
            rc == 0
            and found is not None
            and found["matching_count"] == 3
            and found["items"][0]["assignment"]["id"] == "12",
        )
        check(
            "deterministic page metadata",
            found is not None
            and found["omitted_before"] == 2
            and found["omitted_after"] == 0
            and found["end_of_results"],
        )
        rc, looked, _ = run("lookup", str(current), "--course", "1", "--assignment", "10")
        check(
            "exact lookup retains unavailable status",
            rc == 0
            and looked is not None
            and looked["record"]["submission_status"]["state"] == "unavailable",
        )
        check(
            "observed null differs from unavailable",
            situation is not None
            and situation["due_date_counts"]["observed_null"] == 1
            and situation["due_date_counts"]["unavailable"] == 1,
        )
        check(
            "unknown availability explicit",
            full_situation is not None
            and any(
                item["record"]["submission_status"]["state"] == "unknown"
                for item in full_situation["records"]["assignments"]["items"]
            ),
        )
        check(
            "grade values hidden by default",
            situation is not None
            and situation["records"]["grades"]["items"][0]["record"]["displayed_grade"]["value"]
            is None,
        )
        check(
            "announcement body excluded",
            situation is not None and "body" not in json.dumps(situation),
        )

        old = copy.deepcopy(original)
        old["acquisition"]["started_at"] = "2026-12-31T09:00:00+00:00"
        old["acquisition"]["completed_at"] = "2026-12-31T09:05:00+00:00"
        for entry in old["courses"]:
            for state in entry["sources"].values():
                if state["observed_at"] is not None:
                    state["observed_at"] = state["observed_at"].replace("2027-01-01", "2026-12-31")
        old["courses"][0]["assignments"][0]["due_date"]["value"] = "2027-02-01T23:59:00"
        previous.write_text(json.dumps(old), encoding="utf-8")
        rc, compared, _ = run("compare", str(previous), str(current))
        events = compared["events"] if compared else []
        check(
            "deadline change observed",
            rc == 0
            and any(
                e["field"] == "due_date" and e["status"] == "observed_value_changed" for e in events
            ),
        )
        check(
            "no false score change",
            not any(e["field"] == "score" and e["provider_value_change"] for e in events),
        )
        check(
            "no false submission change",
            not any(
                e["field"] == "submission_status" and e["provider_value_change"] for e in events
            ),
        )
        old["courses"][0]["assignments"][0]["submission_status"] = {
            "state": "observed_null",
            "value": None,
        }
        previous.write_text(json.dumps(old), encoding="utf-8")
        rc, compared, _ = run("compare", str(previous), str(current))
        check(
            "availability transition separate",
            rc == 0
            and compared is not None
            and any(
                e["status"] == "field_became_unavailable" and not e["provider_value_change"]
                for e in compared["events"]
            ),
        )
        old["evidence_profile"]["version"] = 2
        previous.write_text(json.dumps(old), encoding="utf-8")
        rc, compared, _ = run("compare", str(previous), str(current))
        check(
            "incompatible profile safe",
            rc == 0 and compared is not None and compared["status"] == "incompatible",
        )
        old["evidence_profile"]["version"] = 1
        old["acquisition"]["requested_course_ids"] = ["1"]
        old["acquisition"]["observed_course_ids"] = ["1"]
        old["courses"] = old["courses"][:1]
        previous.write_text(json.dumps(old), encoding="utf-8")
        rc, compared, _ = run("compare", str(previous), str(current))
        check(
            "incompatible scope safe",
            rc == 0 and compared is not None and compared["status"] == "incompatible",
        )
        bad = copy.deepcopy(original)
        bad["acquisition"]["completed_at"] = "2027-01-01T08:00:00+00:00"
        bad_path = work / "bad.json"
        bad_path.write_text(json.dumps(bad), encoding="utf-8")
        rc, _, stderr = run("validate", str(bad_path))
        check(
            "invalid chronology rejected without path",
            rc == 1 and "invalid_chronology" in stderr and str(bad_path) not in stderr,
        )
        duplicate = copy.deepcopy(original)
        duplicate["courses"][0]["assignments"].append(
            copy.deepcopy(duplicate["courses"][0]["assignments"][0])
        )
        duplicate["courses"][0]["sources"]["assignments"]["observed_count"] += 1
        bad_path.write_text(json.dumps(duplicate), encoding="utf-8")
        rc, looked, _ = run("lookup", str(bad_path), "--course", "1", "--assignment", "10")
        check(
            "duplicate identity ambiguous",
            rc == 0 and looked is not None and looked["status"] == "ambiguous_identity",
        )
        rc, _, stderr = run("lookup", str(current), "--course", "1", "--assignment", "9" * 33)
        check("oversized identifier rejected", rc == 1 and "invalid_entity_id" in stderr)
        check("offline null-keyring boundary", len(smoke.failures) == 0)
    print(f"{count} projected evidence acceptance checks; {len(failures)} failed")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
