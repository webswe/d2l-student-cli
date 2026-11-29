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
