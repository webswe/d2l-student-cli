# Dependency and Python compatibility review

Reviewed 2026-11-29 against `main` at `2cc4574`. Nothing was merged, and no dependency was changed
by this review: the two open Dependabot pull requests were evaluated in a disposable worktree and
are left exactly as Dependabot opened them.

## Python 3.11, 3.12 and 3.13

`main` as-is, each in its own locked environment (`uv sync --locked --python X`):

| Python | Ruff | Strict mypy | Offline tests |
| --- | --- | --- | --- |
| 3.11.15 | pass | no issues (57 files) | 1708 passed, 3 skipped |
| 3.12.10 | pass | no issues (57 files) | 1708 passed, 3 skipped |
| 3.13.7 | pass | no issues (57 files) | 1708 passed, 3 skipped |

The 3.12 and 3.13 runs were slower on the review machine (about 100 s against 17 s). The time is
spent in the HTTP-client test files (per-test client construction), not in application code; it was
not investigated further. Nothing in the project depends on the interpreter's speed.

## Open Dependabot pull requests

| PR | Change | CI on its own head | On current `main` (this review) |
| --- | --- | --- | --- |
| #2 development tools | `mypy` 2.3.1 to 2.4.1, `pytest` 9.1.1 to 9.2.0, `pytest-mock` 3.15.1 to 3.17.0, `ruff` 0.16.8 to 0.17.4; lock `revision` 3 to 5 | all five checks green | merges cleanly; lock current; ruff, strict mypy and 1708 tests pass |
| #3 runtime | `playwright` 1.63.0 to 1.64.1, `typer` 0.27.2 to 0.28.0 | all five checks green | merges cleanly; lock current; ruff, strict mypy and 1708 tests pass |

Both together, on 3.11, 3.12 and 3.13: ruff passes, strict mypy reports no issues, and 1708 tests
pass (3 skipped) on each interpreter. The advisory audit used by CI
(`pip-audit` against the PyPI advisory database, on the exported runtime lock) reports **no known
vulnerabilities** for the current lock and for the lock with both updates.

### Assessment

* Neither update is needed to fix a known vulnerability; both are routine currency updates.
* Neither changes a documented public behavior of this project. The changes that matter for the
  security model were checked specifically: `typer` 0.28.0 still passes the help, output-safety and
  JSON-purity tests, and `playwright` is used only by the manual login window.
* The lock-file `revision` bump (3 to 5) is a `uv` format change; CI's pinned `uv` 0.11.32 reads
  it (the PRs' own CI passed). Contributors need a `uv` that understands revision 5.
* Recommendation (owner decision): merge #2 and #3 as separate, reviewed pull requests, #3 after a
  manual look at the `typer` and `playwright` release notes. They are already isolated, so no
  separate dependency branch was created and no speculative version change was made on any
  feature branch.

### Runtime dependency note

`playwright` is a runtime dependency because the login window uses it, but it needs a separate
browser download (`playwright install chromium`). That is documented in the README. A future,
optional split of the login dependency from the read-only commands would shrink the default
install; that is a design change and is not proposed here as an engineering fix.

## Not reviewed

Transitive packages were checked only through the advisory audit and the lock; no source review of
third-party code was performed.

## Update 2026-11-30 (Session VII): after the distribution rename

Re-reviewed against `main` at `c0f9093`. The two Dependabot branches had been cut before the rename,
so each was refreshed with a normal merge of `main` (Dependabot's commits kept, no force-push) and
its lock re-checked: `uv lock --check` passes, the workspace entry is `d2l-student-cli`, and the
version is `0.1.0`. Their own CI then ran on the new heads: Windows Python 3.11, 3.12 and 3.13,
build and advisory audit all passed for both.

### Exact lock changes

| Package | Change | Kind | PR |
| --- | --- | --- | --- |
| `mypy` | 2.3.1 to 2.4.1 | direct, development | #2 |
| `pytest` | 9.1.1 to 9.2.0 | direct, development | #2 |
| `pytest-mock` | 3.15.1 to 3.17.0 | direct, development | #2 |
| `ruff` | 0.16.8 to 0.17.4 | direct, development | #2 |
| `ast-serialize`, `librt` | 0.11.2 to 0.13.1, 0.15.0 to 0.16.0 | transitive (of `mypy`), development | #2 |
| `playwright` | 1.63.0 to 1.64.1 | direct, **runtime** | #3 |
| `typer` | 0.27.2 to 0.28.0 | direct, **runtime** | #3 |

No other package moved and no runtime transitive package changed. The runtime graph is 32 packages
before and after.

### Advisories

`pip-audit` 2.10.1 against the PyPI advisory database, on the exported lock (the same method CI
uses), reported **no known vulnerabilities** for the runtime graph and the development graph, for
current `main` and for the combined update. This is a point-in-time lookup, not proof of absence.
Upstream release notes, read directly:

* **Playwright 1.64.1** ships Node.js 24.22.1, a security release that distrusts a compromised CA.
  That affects the Playwright driver's own TLS connections; this project launches a local Chromium
  and never uses the driver for provider traffic, so it is a relevant fix but not a reachable
  exposure here.
* **Typer 0.27.3** (included in 0.28.0) escapes terminal control characters in error messages, a
  hardening that matches this project's output-sanitization goals. 0.28.0 itself fixes a metavar
  detail.
* Nothing in the reviewed notes for `mypy`, `pytest`, `pytest-mock` or `ruff` concerns security.

### Ordinary update versus security-sensitive runtime change

The development tools never ship in the wheel, so a development update can only change how the
project is checked. `typer` and `playwright` are runtime dependencies in the wheel's metadata and
sit on trust boundaries (argument parsing and terminal output; the manual login browser), so they
were checked against those boundaries rather than only against the test suite. `httpx`, `certifi`
and `keyring`, which carry the TLS, origin and credential boundaries, are **not** changed by either
update.

### What was checked beyond the test suite

* **CLI surface (Typer).** The `--help` text of all 48 command and group entries and the results of
  14 malformed invocations (missing and invalid arguments, unknown commands and flags, a bad date,
  an out-of-range option, and ESC-sequence injection attempts) were captured under Typer 0.27.2 and
  0.28.0 and are **byte-for-byte identical**, with identical exit codes. No raw ESC reached output.
* **Playwright.** Importing the CLI, `diagnostics` and `setup` do not import Playwright; the
  `sync_playwright` surface the login code uses is unchanged; strict mypy passes against it.
  **One operational change:** 1.63 expects Chromium build v1243 (153.0) and 1.64.1 expects v1248
  (156.0) in a different folder, so every existing install must re-run
  `uv run playwright install chromium` after the update (see [UPGRADING.md](UPGRADING.md)).
* **A defect this exposed, fixed separately.** A browser that cannot start made `auth login` end
  in an uncaught Playwright exception whose text contains a local profile path. The change that makes
  the missing-browser case common should not also make it a raw traceback; the fix was its own pull request
  (#34), independent of both dependency pull requests, and has since been merged.
* **Ruff 0.17.4.** `ruff check` passes with the unchanged configuration. The whole-file formatter
  would reformat 24 files, the same number as under 0.16.8 on `main`; formatting is not enforced
  (see [DEVELOPMENT.md](DEVELOPMENT.md)) and nothing was reformatted.

### Python versions

Combined update (`main` + both PRs + the launch-error fix + this branch), each in its own locked
environment, one full run per interpreter on the same commit:

| Python | Ruff | Strict mypy | Offline tests |
| --- | --- | --- | --- |
| 3.11.15 | pass | no issues (69 files) | 2636 passed, 10 skipped |
| 3.12.10 (Microsoft Store build) | pass | no issues (69 files) | 2636 passed, 10 skipped |
| 3.13.7 | pass | no issues (69 files) | 2636 passed, 10 skipped |

The skips are host-specific symlink tests. The two Dependabot pull requests' own GitHub CI covers
Windows 3.11, 3.12 and 3.13 separately.

The first 3.12 run failed one test: the installed-wheel acceptance smoke reported that a command
created a file. The cause was the smoke's own scrubbed environment, not d2l: without `SYSTEMDRIVE`
the Microsoft Store build of Python creates a folder named `%SystemDrive%` in the working directory.
`scripts/acceptance_smoke.py` now keeps `SYSTEMDRIVE` and `WINDIR` (neither carries a credential or
profile path), with a regression test. GitHub's runners use python.org builds, so CI could not have
shown this.

### Reproducibility

From a clean `git archive` of the combined commit, building twice in one directory and once from a
second extraction at a different path produced **byte-identical** wheel and sdist each time (same
machine and `uv` 0.11.32). That shows no embedded timestamps, absolute paths or ordering
differences; it does not show cross-machine reproducibility, which CI's own double build covers for
its runner.

### Outcome

The launch-error fix (#34), the runtime update (#3) and the development-tools update (#2) were merged
into `main`, in that order, as separate reviewed pull requests. Students must re-run
`uv run playwright install chromium` after the Playwright update.

## Update 2026-11-30 (final verification): what a wheel installer resolves

`uv.lock` pins `typer 0.28.0` and `playwright 1.64.1`, but a wheel installed without the lock resolves
the newest versions that satisfy the metadata. For the `0.1.0` wheel built from `main` `c711cd5`, a clean
Python 3.12.10 (Microsoft Store build) environment resolved, among others, `typer 0.29.3`,
`playwright 1.65.2`, `httpx 0.29.0`, `keyring 25.7.0` and `certifi 2026.11.20`. Against that unlocked set
(Python 3.13.7, installed wheel, not `src`): 2636 passed, 10 skipped, and `scripts/acceptance_smoke.py`
passed for both `d2l` and `d2l-student`. `pip-audit` reported no known vulnerabilities for either the
frozen lock export or the wheel-resolved set. No constraint change was needed. A scanner result of zero
is a point-in-time observation, not a guarantee. Playwright 1.65.x needs its own Chromium build, so the
"run `uv run playwright install chromium` after a Playwright update" step applies to wheel users as well.
