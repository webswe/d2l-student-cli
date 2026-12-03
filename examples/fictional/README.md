# Fictional offline student demonstration

**Every record in this folder is invented.** The files have no real student,
institution, account, URL, credential or session data. They use supported
snapshot v1 and study-board v1 formats. Exploring them requires no Brightspace
account, configuration, authentication or provider request. Install the CLI
first using the [Windows source-preview instructions](../../README.md#install-on-windows);
installation itself needs network access to obtain dependencies.

Open PowerShell in the repository root. The installed entry point below uses
the local environment and does not run `uv` during the demonstration:

```powershell
$d2l = ".\.venv\Scripts\d2l.exe"
$demo = "examples\fictional"
& $d2l --help
& $d2l guide
& $d2l snapshot inspect "$demo\current.json"
& $d2l student review "$demo\current.json"
& $d2l snapshot compare "$demo\previous.json" "$demo\current.json" --summary
& $d2l study history "$demo\board-v1.json" "$demo\board-v2.json" "$demo\board-v3.json" "$demo\board-v4.json"
& $d2l student workspace "$demo\current.json" --board "$demo\board-v4.json" --previous "$demo\previous.json"
& $d2l student situation "$demo\current.json" --due-from 2027-02-12 --due-to 2027-02-12 --previous "$demo\previous.json" --json
& $d2l study plan "$demo\board-v4.json"
```

`current.json` contains three fictional courses. One assignment source failed;
another course has a successful read with zero saved assignments. Announcements
were not requested in `previous.json` but are present in `current.json`. The
star-map due date and a displayed practice-grade string changed. These are
**saved observations**, not proof of creation, completion, institutional origin
or provider-wide completeness. A sample grade value is visible only with
`--show-grades` in review and workspace reports. Announcement bodies remain in
the raw snapshot file; do not treat a report as anonymous.

`board-v1.json` imports two assignment references. Revisions 2–4 add a
standalone personal action, mark it in progress, then manually mark one linked
action done. The board's `33.3%` is **personal planning progress**, not an
academic completion rate. One fictional personal note is stored in the board;
`study plan` hides it unless `--show-notes` is supplied. `study show` has a
different default, so use `--hide-notes` when viewing or exporting that report.
The four supplied board revisions have a verified adjacent hash chain, which
does not authenticate their author.

To make a new personal revision, choose a **new output filename**. These
commands write only the files you name and refuse overwrites:

```powershell
& $d2l study add "$demo\board-v4.json" "Fictional practice questions" --priority high --target-date 2027-02-22 --output board-v5.json
& $d2l study find board-v5.json --query "Fictional practice questions"
# Copy the exact UUID printed by find into the next command.
& $d2l study update board-v5.json --task ACTION-UUID --state in_progress --output board-v6.json
& $d2l study plan board-v6.json --priority high
```

For report formats, choose unused destinations; each report is explicit and
exclusive. A second attempt using the same name fails without overwriting it:

```powershell
& $d2l student workspace "$demo\current.json" --board "$demo\board-v4.json" --format markdown --output fictional-workspace.md
& $d2l student workspace "$demo\current.json" --board "$demo\board-v4.json" --json --output fictional-workspace.json
& $d2l study plan "$demo\board-v4.json" --format text --output fictional-plan.txt
```

The checked-in files are safe to share because they are fictional. Files you
later create from your own account may contain course names, identifiers,
assignment titles, displayed grades, announcement bodies, personal notes and
local planning state. Keep real snapshots, boards and reports out of public
issues and repositories. See [privacy and safe sharing](../../docs/SAFE_SHARING.md).
