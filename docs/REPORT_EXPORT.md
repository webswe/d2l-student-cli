# Explicit local report export (`--output`)

`student workspace`, `study plan`, and `guide` also use the exclusive exporter
for explicitly requested text, Markdown or JSON reports. Their read-only
inputs and defaults are described in [STUDENT_WORKSPACE.md](STUDENT_WORKSPACE.md).

`d2l study create`, `add`, `update`, `batch`, and `restore` use explicit new
`.json` destinations for immutable personal board revisions. `study show`,
`reconcile`, `history`, `compare`, and `find` can export bounded human or JSON
reports. See [STUDY_BOARD.md](STUDY_BOARD.md).
The exclusive exporter is not changed to permit in-place overwrites.

Offline `student packet` and `student workflow` use the same exclusive exporter
for text, Markdown and JSON. See [STUDENT_PACKET.md](STUDENT_PACKET.md).

`snapshot`, `grades overview`, `assignments dashboard`, `assignments plan`, `announcements overview`,
`student overview` and `student briefing` accept `--output PATH`. It replaces printing the report to
stdout with creating one **new** local file. Nothing is written unless you pass
it; there is no default path, configuration key or environment variable.

```text
d2l snapshot --json --output snap-2026-11-29.json
d2l snapshot --format markdown --output report.md
d2l grades overview --search quiz --output grades.txt
```

## Rules

| Rule | Behavior |
| --- | --- |
| Extension must match the format | `--json` → `.json`; `--format markdown` → `.md`/`.markdown`; text → `.txt`. This avoids creating a runnable file name such as `.bat`. |
| No overwrite | An existing file, directory, symlink or dangling symlink is refused (exit 2 before login; exit 1 if it appears later). |
| Validated before login | A rejected destination exits `2` before credentials or the network are touched. |
| Path restrictions | No `..`, no empty/control/bidi characters, no UNC or `\\?\` paths, no `:` stream syntax, no Windows device names (`CON`, `NUL`, `COM1`…), no trailing dot or space, at most 240 characters. |
| Parent directory | Must already exist, and must not be a symlink or Windows junction. Nothing is created for you. |
| Atomic exclusive publication | The report is written to a private temporary file in the same directory, flushed and `fsync`ed, then hard-linked to the final name; the link fails if the name exists, so a file or symlink created after validation is never replaced or written through. The temporary file is removed on every path. |
| Bounded | At most 5 MiB of UTF-8. |
| Fail closed | A filesystem without hard links (some FAT/network shares) fails with `publish_failed`; nothing is written. |
| No partial files | A write failure leaves no file under the final name. |
| Total failure writes nothing | If every requested read failed, no report is written (exit 1). A *partial* report is written, with failed sources marked, and a warning goes to stderr. |
| Clean streams | stdout stays empty when `--output` is used (so `--json` stdout is never mixed); the confirmation and the privacy notice go to stderr. |
| Content | Only the existing renderers' output (the same text as printed). Never credentials, cookies, session data or provider URLs. |

Errors print a fixed code (`destination_exists`, `parent_is_link`,
`name_not_portable`, `extension_mismatch`, `report_too_large`, `write_failed`,
`publish_failed`, …), never the path or the OS error text.

## Privacy

Exclusive publication protects an existing destination; it does not make the
report anonymous. See [safe sharing](SAFE_SHARING.md) for the contents and
defaults of snapshots, boards and report formats.

`student review` uses this same exclusive exporter for text, Markdown and JSON.
It reads only the explicitly named snapshot input files; `--output` is the only
way it writes an academic report. A saved review can contain private displayed
grade strings when `--show-grades` was requested. See
[STUDENT_REVIEW.md](STUDENT_REVIEW.md).

The file contains academic records. On POSIX it is created `0600`. On Windows
its permissions are **inherited from the folder**; the tool does not change
them, so choose a folder only you can read, and do not place exports in a
cloud-synced or shared directory unless that is intended.

## Residual limits

Only the destination's immediate parent and final name are checked for links;
a link higher in an absolute path is resolved by the operating system. The
temporary file briefly exists with a `.d2l-report-*.tmp` name in the target
folder and is removed even on failure, but a crash or power loss could leave
one behind.

This replaces the earlier proposal in
[REPORT_EXPORT_DESIGN.md](REPORT_EXPORT_DESIGN.md) with an implementation. It
deliberately extends that design to JSON, because the Windows PowerShell 5.1
`>` redirect writes UTF-16 and a JSON snapshot is the input for
`d2l snapshot compare` ([SNAPSHOT_COMPARE.md](SNAPSHOT_COMPARE.md)). The Agent
generator's stricter current-directory-only policy is unchanged.
