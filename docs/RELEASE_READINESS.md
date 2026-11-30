# Release-readiness assessment

Assessment date: 2026-11-28, against public `main` `a0e10fe`. This is an
assessment only. **Nothing was renamed, tagged, published or released**, and no
approval is implied. Package-name facts below came from one unauthenticated
public PyPI lookup on that date and must be re-checked before any decision.

> **Update 2026-11-30:** the distribution was renamed to `d2l-student-cli` (see
> [DISTRIBUTION_NAMING.md](DISTRIBUTION_NAMING.md)); statements below about the name `d2l-cli` describe the
> state on the assessment date.

> **Update 2026-11-30 (final verification, `main` `c711cd5`):** the Dependabot pull requests #2 and #3, the
> distribution rename (#33), the browser-launch fix (#34) and the release-provenance hardening (#35) are
> all merged, and no pull request is open. The "Package-name collision", "Reproducibility" and "Release
> gates" sections below describe the 2026-11-28 state: CI and the final-verification run compare two builds (byte-identical;
> see [RELEASING.md](RELEASING.md)), `d2l-student-cli` returned
> HTTP 404 on 2026-11-30 (an observation, not a reservation), and the changelog is folded into a single
> `0.1.0 (release date pending)` section. Still owner actions: the tag, any index
> upload, the GitHub Release and the first supervised provider validation.

> **Update 2026-11-30 (Session IX):** the changelog heading is dated `0.1.0 (2026-11-30)` in a separate release-preparation
> pull request. Dating it does not tag, publish or release anything; those remain separate owner approvals.

## Summary

| Area | State | Blocking? |
| --- | --- | --- |
| Offline quality gates (pytest, ruff check, strict mypy) | Green on `main` in CI (Windows 3.11/3.12/3.13) | No |
| Build and distribution inspection | Wheel and sdist build; `scripts/verify_dist.py` runs in CI | No |
| Dependency advisories | `pip-audit` on the frozen runtime export: no known vulnerabilities (2026-11-28) | No |
| **Distribution name** | `d2l-cli` is **already registered on PyPI** by an unrelated project (v0.3.0, "Read-only CLI client for D2L Brightspace student APIs, built for AI agents") | **Yes** |
| Live provider evidence | One institution only; many features offline-tested only | Not for a beta; must be stated |
| Platform | Windows only (Credential Manager); CI is Windows | Must be stated |
| Version/date | `0.1.0`, changelog proposed as 2026-11-30 (Session IX), no tag, no release | Owner action |

## Package-name collision

* `pyproject.toml` declares `name = "d2l-cli"`; the console script is `d2l`; the
  import package is `d2l_cli`.
* On 2026-11-28 `https://pypi.org/pypi/d2l-cli/json` returned an existing project
  (v0.3.0) with an overlapping purpose. Publishing under that name is impossible
  and, even by other means, would confuse users and risk dependency confusion.
  `https://pypi.org/pypi/d2l-student-cli/json` returned 404 (unclaimed at that
  moment; names can be taken at any time).
* Two further collisions would remain after a distribution rename: the import
  package `d2l_cli` and the `d2l` script may clash with that project if both are
  installed in one environment. Whether that project uses the same names was not
  inspected (its code was deliberately not downloaded or run).

### Proposed naming strategy (for owner decision)

1. Distribution name `d2l-student-cli`, matching the public repository name.
2. Decide whether to also rename the import package (for example
   `d2l_student_cli`) and the script. Renaming only the distribution is the
   smallest change; renaming the import package avoids a file-level clash.
3. Reserve the name only by publishing, which needs separate approval; do not
   publish placeholders.

### Changes a rename would require

* `pyproject.toml`: `project.name`; with `uv_build`, a `module-name` setting if the
  import package differs; entry point target; URLs already use the repository name.
* `src/d2l_cli/cli.py` and `diagnostics.py` call `importlib.metadata.version("d2l-cli")`
  (`--version`, diagnostics): update to the new distribution name, with tests.
* `uv.lock` regeneration, `scripts/verify_dist.py` metadata expectations, CI
  wheel-smoke step, README/RELEASING/SECURITY text, and every `d2l_cli` import and
  `monkeypatch` target if the import package is renamed (large mechanical diff;
  do it in its own PR and before any in-flight feature branch merges, or rebase
  every branch afterward).
* Stored-session compatibility: the credential namespace is `d2l-student-cli`
  already (see `tests/test_credential_namespace.py`); verify it is unaffected.

## Reproducibility and supply chain

* Build backend `uv_build>=0.11.32,<0.12.0`; `uv.lock` checked in CI
  (`uv lock --check`); CI pins third-party actions by commit SHA.
* Wheel is pure Python (`py3-none-any`). The sdist contains `src/`, `README.md`,
  `LICENSE`, `pyproject.toml` only (no tests, docs or scripts); a source
  distribution therefore cannot run the test suite. Decide whether that is
  acceptable before an sdist is published.
* Not yet present: a reproducible-build comparison (two builds with identical
  hashes), SBOM, build provenance/attestation, and trusted-publishing setup.
  Recommended before a first upload, not required to keep developing.
* Runtime dependency `playwright` is large and requires a separately installed
  browser; `README` should keep stating this. Dependency advisory audit runs in CI
  on the frozen runtime export.
* Open Dependabot PRs #2 (dev tools) and #3 (runtime deps) have all five CI checks
  passing as last observed; they change `pyproject.toml` and `uv.lock`, so merge
  them deliberately, one at a time, and re-run the checklist. They will conflict
  with any branch that also edits `uv.lock`.

## Python and platform

* `requires-python >=3.11`; classifiers and CI cover 3.11, 3.12, 3.13. Local checks
  on 3.14 were not part of CI and are not a support claim.
* Windows is the only supported platform. Linux/macOS are untested; the Credential
  Manager dependency means they are unsupported rather than merely untested.

## Release gates (proposed)

1. Owner decision on the distribution name (and import package/script).
2. Rename PR (if chosen) merged and CI green.
3. Pending feature PRs and Dependabot PRs resolved; `main` CI green.
4. `docs/RELEASING.md` offline acceptance checklist run from a clean checkout.
5. Release notes limitations reviewed (Windows only, one validated institution,
   experimental calendar/quiz/discussion commands, completeness `unknown`).
6. Changelog dated; annotated tag created by the owner only after that commit's CI.
7. Publication to a package index, GitHub Release creation and any installer are
   separate explicit approvals. None is automated.

## Formatting baseline

`ruff format --check .` on `main` reports **25 files** that would be reformatted
(including `src/d2l_cli/cli.py`). A formatting-only change touches large parts of
`cli.py`, which the open feature branches also edit, so it would conflict with all
of them. Recommendation: do not open a formatting PR while feature PRs are
pending; run it as the first change after they merge, as a single behavior-free
commit verified by an identical test result. CI does not currently run
`ruff format --check`, so the debt does not fail CI.

## Test organization

Fictional course/assignment/grade fakes are duplicated across
`tests/test_snapshot_service.py` and later test modules. A shared `tests/fakes.py`
would reduce this, but moving them rewrites imports in several files; defer until
feature PRs have merged to avoid conflicts.

## Existing documentation checked

`README`, `SECURITY.md`, `RELEASING.md`, `CHANGELOG.md` state the beta/pending
status accurately for `0.1.0`. After a rename they need the new distribution name
in install instructions.
