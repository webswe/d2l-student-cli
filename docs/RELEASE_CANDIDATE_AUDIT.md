# Release-candidate audit (2026-11-30)

**Status: an audit and a recommendation. Nothing was renamed, tagged, published or released.** It
extends [RELEASE_READINESS](RELEASE_READINESS.md), [RELEASING](RELEASING.md) and
[DISTRIBUTION_NAMING](DISTRIBUTION_NAMING.md), and was checked against `main` at `3015095`.

> **Update:** the rename described below has since been applied (owner-approved); the table and
> checks below describe the pre-rename state. See [DISTRIBUTION_NAMING.md](DISTRIBUTION_NAMING.md).

## What was verified

| Area | Finding |
|---|---|
| Metadata | Name `d2l-cli`, version `0.1.0`, MIT with a `LICENSE` file, Python `>=3.11`, classifiers for 3.11-3.13, project URLs all on this repository. |
| Executables | `d2l` and `d2l-student`, both `d2l_cli:main`; import package `d2l_cli`. Both run from an installed wheel. |
| Version lookup | Independent of the distribution name (`app_version`), and tests now read the name from `pyproject.toml`. |
| Credential store | Service name `d2l-student-cli`, independent of the distribution name; stored sessions survive a rename. |
| Lock | `uv lock --check` passes. |
| Distributions | Wheel and sdist build, `scripts/verify_dist.py` passes, and CI builds twice and compares hashes. The sdist holds only `LICENSE`, `README.md`, `pyproject.toml` and `src/`. |
| CI | Windows 3.11/3.12/3.13 matrix, build job, pinned `pip-audit`; workflow `contents: read` only, no secrets, `persist-credentials: false`, actions pinned by SHA. |
| Fresh-install acceptance | `scripts/acceptance_smoke.py` runs against an installed wheel in CI and locally (offline, fictional data, null keyring). |
| Tests | 2524 passed, 10 skipped (host-specific symlink tests) on `main`. |

## Public name availability (public information only)

Checked 2026-11-30 against `https://pypi.org/pypi/<name>/json` and the simple index:

| Name | Result |
|---|---|
| `d2l-student-cli` | HTTP 404 (not registered) |
| `d2l_student_cli` | HTTP 404 |
| `d2l-student` | HTTP 404 |
| `d2l-cli` | HTTP 200: a different author's project (0.3.0, last upload 2026-09-24) |

A 404 is a point-in-time observation. **It does not reserve the name**; only a first upload does.
Re-check on the day of any publication, including the normalized spellings.

## Minimum change to rename the distribution (rehearsed, not applied)

On a disposable checkout of `main`, exactly two files change:

1. `pyproject.toml`: `[project] name = "d2l-student-cli"` and add
   `[tool.uv.build-backend] module-name = "d2l_cli"` (uv_build otherwise looks for
   `src/d2l_student_cli/`).
2. `uv.lock`: `uv lock` replaces the `d2l-cli` entry with `d2l-student-cli`.

Result of the rehearsal: `uv lock --check` passes, the full offline suite passes (2524 passed, 10
skipped), wheel and sdist build as `d2l_student_cli-0.1.0*`, `verify_dist.py` passes, a clean-venv
install exposes both `d2l` and `d2l-student`, `--version` still works, and the installed-wheel
acceptance smoke passes. The import package, both executables and the credential service are
unchanged. Prose that calls `d2l-cli` the *distribution* (README "Names", this directory's naming
and release docs) should be updated in the same change; it is documentation, not behavior.

## Decision B: distribution identity

**Recommendation: rename to `d2l-student-cli`, then keep the `d2l` and `d2l-student` executables.**
It matches the repository and the credential-store name, avoids the other project's name and its
`d2l` launcher collision on the *index*, and costs two files. Remaining blockers before doing it:
the owner's decision, and a same-day availability re-check. Do not rename the import package.

## Decision C: conditions before a first public release

> **Update 2026-11-30 (final verification):** conditions 1 and 2 below are met (rename #33 and the
> Dependabot pull requests #2 and #3 are merged, with green CI on `main` `c711cd5`), the
> release-note limitations (condition 3) are in the folded `0.1.0` changelog section, and a fresh-clone
> run, two-build comparison and provenance record exist for `c711cd5`. Conditions 4 and 6 (changelog
> date, tag, index upload, GitHub Release) remain owner approvals. The list below is the original
> 2026-11-29 wording.

Real blockers (from [RELEASING](RELEASING.md)'s own definition of a blocker), none of which this
session could clear for the owner:

1. **Name decision and the rename PR merged** with green CI.
2. **Open Dependabot PRs #2 and #3** (opened 2026-11-14, touching `pyproject.toml` and `uv.lock`) are
   resolved: reviewed and merged, or closed with a reason. Their CI predates the Session V merges and
   their mergeability is unknown.
3. **Release-note limitations reviewed against the evidence**: Windows only; one validated
   institution; calendar, quizzes and discussions experimental; `content_toc` and syllabus
   discovery not provider-verified (its supervised-validation procedure is proposed separately); grade
   and announcement completeness `unknown`. The README must not claim more than the evidence.
4. **Changelog dated** and the version confirmed by the owner (`0.1.0` is a placeholder).
5. **The maintainer checklist run from a fresh clone at the release commit**, with CI green on that
   exact commit and artifact checksums recorded.
6. **Separate owner approvals** for the tag, the package-index upload and any GitHub Release.

Not blockers (improvements): `playwright` as a hard dependency (about the install size; used only by
`auth login`), Windows-only support, the whole-file `ruff format` debt in a few older files, and
publishing to an index at all (installing from the repository remains supported).

## After publication (not before)

README install instructions currently say to install from source and warn about `d2l-cli`; they
must change only in the same release step that publishes, and keep a clear warning about the other
project.
