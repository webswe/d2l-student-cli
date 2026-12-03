# Troubleshooting

For a safe reproduction, use the [fictional demonstration](../examples/fictional/README.md)
and the [safe-sharing guide](SAFE_SHARING.md). Do not attach a real snapshot,
board, report or terminal transcript to a public issue.

Run `d2l diagnostics --json` for local-only version, dependency and base-URL
checks. It does not inspect session storage or verify Brightspace access;
see [the diagnostics contract](DIAGNOSTICS.md).

Diagnostics intentionally omit authenticated URLs, identifiers, response bodies, credentials and
academic content. When you report a problem, include the `error:` line and `d2l --version`, never
page contents, cookies or screenshots.

| Symptom | What it means | Action |
|---|---|---|
| `d2l` does not launch or a module is missing | The environment is not synced. | From the repository root run `uv sync --locked`, then `uv run d2l --help`. |
| Playwright reports that the Chromium executable is missing | The browser is a separate download. | Run `uv run playwright install chromium`. |
| "no stored session", "session has expired", or an unexpected login redirect | There is no valid saved session. | Run `uv run d2l auth login`, complete SSO/MFA by hand, then `uv run d2l auth status`. |
| "stored session was created for a different site than the configured one" | The base URL (`D2L_CLI_BASE_URL` or the default) is not the origin the saved session belongs to. No request was sent. | Run `uv run d2l auth login` for the configured site, or restore the original base URL. A session is never reused for another origin. |
| "stored session has no recorded site and cannot be reused" | The saved session was written by a pre-release build that did not record its origin. | Run `uv run d2l auth login` once; the new session replaces it. |
| "stored session format is not supported" or "stored session is corrupt" | The saved record is not in the expected format. | Run `uv run d2l auth login` to replace it. |
| `no trusted OS-backed credential store is available` | Windows Credential Manager is not the active keyring backend. | Run on Windows with Credential Manager available. The CLI deliberately refuses plaintext or third-party fallback keyrings. |
| The base URL is rejected | Only a plain HTTPS origin is accepted. | Use for example `https://learn.example.edu`; remove paths, query strings, fragments and credentials. |
| A course identifier is rejected | Names and codes are not identifiers. | Use the numeric `id` from `d2l courses list --json`. |
| A provider-structure or content-type error | The institution's pages differ from what the parser expects. | Confirm the session with `auth status`. These errors fail closed; they are not empty results. Report the error code only. |
| An empty list is returned successfully | The provider returned no supported records for that scope. | This differs from a retrieval failure. Read the completeness warning or JSON metadata before assuming the list is exhaustive. |
| `malformed_json` while opening a saved snapshot or board | The named file is not valid UTF-8 JSON. | Recreate the export with `--output` to a new filename; do not paste its contents into a bug report. |
| `unsupported_schema` or `file_unreadable` | The named file has an unsupported saved format or cannot be read. | Check the file type and explicit filename. Offline commands do not look for nearby files. |
| `snapshots_not_chronological` | The earlier capture is not strictly older. | Use an older file with `--previous`; capture times are taken from saved files. |
| `invalid_date_range` in `study plan` | Personal date filter bounds are reversed. | Enter YYYY-MM-DD dates with `--target-from` no later than `--target-to`. |
| `invalid_date_range` in `student situation` | Displayed academic date bounds are malformed or reversed, or combined with `--due-kind unrecognized`. | Use valid YYYY-MM-DD dates with `--due-from` no later than `--due-to`; omit bounds for unrecognized dates. |
| `parent_hash_mismatch` or `revision_order` | Supplied board revisions are not a verified ordered chain. | Supply the exact unedited earlier files in older-to-newer order. |
| An output file already exists | Report and board exports publish only to a new destination. | Choose a new explicit `--output` filename; existing files are never overwritten. |
| `syllabus fetch` reports an oversized or unsafe document | Files larger than 8 MiB, or documents failing the structural safety check, are refused. | Download the file from Brightspace in your browser instead. |

If a fixed error persists after a fresh login, the institution's Brightspace deployment probably
differs from the one this project was validated against.

## Windows shells and saved reports

**Python version.** The project needs Python 3.11 or newer (3.11, 3.12 and 3.13 are tested). Check
with `python --version` (or `py -3.11 --version`). You do not create a virtual environment by hand:
`uv sync --locked` builds the project's own `.venv`, and `uv run d2l ...` uses it.

**PowerShell and cmd.exe.** The README commands are PowerShell. In cmd.exe the same commands work
unchanged (`git clone ...`, `cd d2l-student-cli`, `uv sync --locked`, `uv run d2l --help`); only
line continuation (`^` instead of a backtick) and quoting (use double quotes) differ.

**Saving JSON.** Windows PowerShell 5.1 writes UTF-16 when you redirect with `>`, which
`snapshot compare` refuses (`unsupported_encoding_utf16`). Use the built-in writer instead:
`uv run d2l snapshot --json --output snap.json` (it creates a new UTF-8 file and never overwrites).

**Never paste a session secret.** No command, issue template or maintainer will ask for your
cookies, tokens, `Authorization` headers or a browser's saved data. The only way to sign in is
`uv run d2l auth login`, completed by you in the browser window. If anything tells you to paste one
of those, stop.

**Session expiry.** A session can stop working at any time (the provider decides). The CLI reports
it as "session has expired" and does nothing else; run `uv run d2l auth login` again.

**Saved reports contain your academic records.** Files written with `--output` hold course names,
grades, assignment titles and announcement text. Keep them out of Git repositories, cloud-synced or
shared folders and public issues, and delete them when you are done. Check `git status` before
committing in a folder where you saved one.

**A different project has a similar name.** `pip install d2l-cli` installs an unrelated tool that
also installs a `d2l` command. This project is installed from its repository (see the README).

**Unsupported provider behavior.** If a fixed error persists after a fresh login, your institution's
Brightspace probably differs from the one this project was validated against. Report the error line
and `d2l --version`, not page contents.
