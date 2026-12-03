# First-time student evaluation: observer checklist

**Human testing status: PENDING HUMAN VALIDATION.** This is a protocol, not a
record of a participant, completion rate or elapsed time. Use the separate
[participant walkthrough](FIRST_TIME_STUDENT_EVALUATION.md) and the checked-in
fictional bundle. Do not lead the participant through commands unless they ask
for assistance; record each hint by task number and the resulting outcome.

Before a session, confirm the candidate commit, Windows and Python version,
fresh source install, working `d2l --version`, and that only fictional files
will be used. Do not request credentials or live Brightspace access. Observe
locally without recording a screen or terminal transcript.

| Task | Starting condition | Observable success | Confusion or failure indicator | Assistance record |
|---|---|---|---|---|
| 1. First launch | Source install complete | Finds version and root help. | Uses unrelated `d2l-cli` package or cannot find entry point. | None / hint / direct instruction; note wording only. |
| 2. Live versus offline | No login | Identifies `auth login` and snapshot capture as live; saved-file commands as offline. | Assumes inspecting a file authenticates it or that demo needs login. | Same categories. |
| 3. Open evidence | `current.json` named | Opens inspection or review; recognizes three fictional courses. | Tries to capture a live snapshot or expects implicit file discovery. | Same categories. |
| 4. Source limits | Current snapshot open | Distinguishes successful empty course 202 assignments from failed course 303 assignments; notes unknown totals. | Calls failed/unknown source “no assignments” or complete. | Same categories. |
| 5. Compare | Previous and current files named | Finds a changed saved due date and incomparability from missing/failed source evidence. | Treats change as verified creation/deletion or submission. | Same categories. |
| 6. Plan | Board v1–v4 named | Uses v4, finds manual done count and 33.3% personal progress. | Calls it official academic completion. | Same categories. |
| 7. Revise | V4 available; chosen new names | Adds action, finds UUID, writes another revision with `in_progress`; originals unchanged. | Searches v4 for the new action, overwrites a revision, or guesses an ID. | Same categories. |
| 8. Workspace | Current, previous, board named | Opens workspace with `--board` and `--previous`; identifies source and manual sections. | Assumes matching IDs verify institution origin. | Same categories. |
| 9. Export | Fresh destination chosen | Writes Markdown to new file; second write refuses overwrite. | Uses shell redirection or believes a collision overwrote data. | Same categories. |
| 10. Recover/share | Missing name and fictional files | Sees bounded error and names grade, note, body, identifier and raw-file sharing risks. | Shares raw records or assumes hidden values make a report anonymous. | Same categories. |

For each task, record **not attempted / completed unaided / completed with
hint / incomplete**, the assistance category, and a short paraphrase of the
confusion. Do not record participant identity, institution, local path, exact
terminal output, screenshots, real records or credentials. Ask permission
before retaining any feedback. Keep feedback as task-number observations with
fictional examples only; delete temporary evaluation reports after review.

An automated or developer dry run can verify commands and fixtures, but must
be labeled as such. It cannot fill any human outcome row or change this page's
human-testing status.

Session XXV executed `scripts/verify_fictional_demo.py` against an isolated
installed wheel as a **developer dry run**. The result verifies the scripted
path only; no independent student was observed.
