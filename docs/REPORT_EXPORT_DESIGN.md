# Explicit local report export: threat-reviewed design

> **Update:** an implementation of this design now exists on the feature branch that adds
> `--output`; see [REPORT_EXPORT.md](REPORT_EXPORT.md) for what it does and where it
> deliberately differs (JSON export is included). The text below is the original proposal.

Status at the time of writing: **proposal only.** No export command shipped. `d2l snapshot --format
markdown` writes to stdout; a student can redirect it with the shell
(`d2l snapshot --format markdown > report.md`), which is the user's own explicit
action and needs no application code. This document records what a built-in
`--output` option would have to satisfy, so it is not added casually.

## Why it is deferred

A report file contains academic records. A built-in writer adds new persistent
storage, a new path-handling surface and Windows-specific hazards. The shell
redirect already covers the use case without any of them, so the added value must
justify the review cost and the owner has not requested it.

## Requirements for any future `--output <path>`

1. **Explicit only.** No default path, no config key, no environment variable.
   The report is built entirely in memory first; nothing is created if any source
   read fails fatally.
2. **No overwrite.** Create with exclusive semantics (`O_CREAT | O_EXCL`, i.e.
   `open(path, "xb")`). An existing path, directory, symlink or junction is an
   error. An `--overwrite` policy needs its own review.
3. **Path safety.** Reject empty paths, NUL/control characters, Windows reserved
   device names (`CON`, `NUL`, `COM1`...), alternate data streams (`:` after the
   drive), trailing dots/spaces, UNC and device (`\\?\`, `\\.\`) paths, and
   anything whose resolved parent is not an existing real directory owned by the
   user. Resolve the parent, not the final component, and re-check after open.
4. **Symlink/junction substitution.** Open the parent directory first where the
   platform allows, create the file exclusively, then verify with `fstat` that
   the opened handle is a regular file with one link. On Windows, refuse reparse
   points on the final component and on every ancestor below the user profile.
5. **Atomic, no partial files.** Write to an exclusive temporary file in the same
   directory, flush and `fsync`, then `os.link`/rename to the final name without
   replacing. On any error delete the temporary file. A crash may leave only a
   clearly named temporary file, never a truncated final report.
6. **Bounded size.** Reject reports above a fixed ceiling (for example 5 MiB)
   before writing.
7. **Permissions.** POSIX mode `0600`. On Windows the file inherits directory
   ACLs; the command must say so rather than claim privacy.
8. **Content.** Only the already-sanitized Markdown renderer output
   (`render_snapshot_markdown`): never credentials, cookies, session data,
   provider URLs or detail references.
9. **Disclosure.** Print a one-line stderr notice: "This file contains academic
   records; store and share it accordingly." Never print the file contents.
10. **Format.** Markdown only (no HTML, no JSON export through this path; JSON
    already has stdout redirection and a machine contract).

## Tests that must accompany it

Traversal (`..`), absolute vs relative, existing file/dir, symlink and junction
final component and ancestor, reserved device names, ADS, long paths, read-only
directory, disk-full simulation (no partial file), size ceiling, concurrent
creation race (two processes), cleanup of the temporary file on exception, and
that no file is created when option validation or a source read fails.

## Recommended decision

Keep stdout plus shell redirection as the supported export path. Revisit a
built-in option only on explicit owner request, implemented as a single small
module with the above tests and its own PR. Do not copy the Agent Integration
file-publication code from PR #13 while that PR is unmerged; reuse it afterward if
its guarantees match this list.
