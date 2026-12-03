# Release process

**Current candidate note (Session XXV):** the annotated `v0.1.0` tag already
points to an earlier source commit, not the present candidate. It has no
GitHub Release or published distribution. The earlier first-release sequence
below is historical where it says the tag is still to be created. Never move
the tag or publish different source under an already used version. The owner
must decide the next PEP 440 version before any release candidate is built for
sharing; see [the current beta assessment](BETA_READINESS.md).

This project uses Python package metadata and Git tags for different but
coordinated purposes. Releases are owner-approved, local-first operations; no
automation may push, publish, or create a final tag without explicit approval.

## Version policy

- `pyproject.toml` is the package-version source of truth. Regenerate and check
  `uv.lock` whenever that value changes.
- Final releases use PEP 440 `X.Y.Z` package metadata and a `vX.Y.Z` Git tag.
- A pre-release that will be built or shared as a package must use PEP 440
  metadata such as `0.2.0rc1` before building. Its Git tag may use the readable
  form `v0.2.0-rc.1`, but the tag and package metadata must identify the same
  release stage.
- Never upload two different artifacts with the same package version. Never
  move or rewrite a published tag; correct a bad release with a new version.
- Keep `CHANGELOG.md` under an `X.Y.Z (release date pending)` heading until the maintainer
  approves the final release, then replace `(release date pending)` with the date, giving
  `X.Y.Z (YYYY-MM-DD)`.

The first public version is `0.1.0`. After acceptance it receives an annotated `v0.1.0` tag on
the final release commit, created only after the commit that dates the changelog has passed CI.
A published tag is never moved. For later cycles, set pre-release package metadata before
creating distributable RC artifacts.

## Distribution checks and naming

CI builds the wheel and sdist, runs `scripts/verify_dist.py` (forbidden files, console script,
metadata, license, and no concrete local user path or personal email address in any shipped text
file), and builds a second time to confirm both artifacts are byte-identical. Run the same
`uv build` twice locally and compare checksums before an owner-approved release. The index name
`d2l-cli` belongs to an unrelated project; see [DISTRIBUTION_NAMING.md](DISTRIBUTION_NAMING.md)
before any publication. Nothing in this repository publishes automatically.
The current audit, rename rehearsal and first-release conditions are in
[RELEASE_CANDIDATE_AUDIT.md](RELEASE_CANDIDATE_AUDIT.md); how to merge without surprising attribution is in
[MERGE_AUTHORSHIP.md](MERGE_AUTHORSHIP.md).

## Offline acceptance checklist

Run from a clean checkout with Python 3.11 and the locked environment:

```powershell
uv sync --locked
uv lock --check
uv run pytest -q
uv run ruff check .
uv run mypy --strict src
uv run d2l --help
uv build
git diff --check
git status --short --branch
```

Also scan the exact frozen runtime dependency export with a reputable Python
advisory scanner. Review every result against the upstream advisory and
application reachability; a newer package version by itself is not evidence of
a vulnerability. If remediation is needed, constrain the affected runtime
dependency in `pyproject.toml`, update only that package in `uv.lock`, and
repeat the complete acceptance checklist. `uv sync --locked` uses the exact
hashed lock, while an installed wheel resolves the compatible constraints in
its metadata; security floors needed by wheel users therefore belong in
`pyproject.toml`, not only in the lockfile.

Build into a temporary directory when verifying an uncommitted candidate so
artifacts do not enter the repository. Inspect the wheel's `console_scripts`
metadata, install it into a new temporary virtual environment, and run the
installed `d2l --help`. Tests and smoke commands must not make live Brightspace
requests. Live acceptance, when explicitly authorized, is a separate bounded
step and must never print or persist academic data or credentials.

Before tagging, verify all of the following:

1. `CHANGELOG.md` describes the release and carries the approved date.
2. Package and lockfile versions match the intended final or pre-release stage.
3. The full offline acceptance checklist passes.
4. The intended commit is reviewed and the working tree contains no unrelated
   staged or modified files.
5. The owner explicitly approves the final commit, tag, and any push or package
   publication as separate actions.

## First-release preparation sequence (0.1.0)

An ordered checklist for turning the current `main` into the first public release. Every step
that changes the repository is a normal reviewed pull request; the last three need the owner.

1. **Resolve open decisions** (status 2026-11-30): the two Dependabot pull requests (#2, #3) and the
   distribution rename (#33) are merged, and the `--version` banner stays `d2l-cli <version>` for
   `0.1.0` (see [RELEASE_CANDIDATE_AUDIT.md](RELEASE_CANDIDATE_AUDIT.md)). The distribution-name check
   below is repeated on the day of any upload.
2. **Re-check the name** `d2l-student-cli` on the package index on the day of any upload; a 404 is
   an observation, not a reservation.
3. **Freeze**: `main` has green CI on its latest commit and no feature pull request is pending.
4. **Fold the changelog**: done. The former `Unreleased` entries are merged into a single `0.1.0`
   section with the known limitations, and an empty `Unreleased` heading remains for later work. The
   heading was dated `2026-11-30` in its own reviewed commit (step 8, first item); dating the changelog
   does not tag, publish or release anything. If the real release happens on a later day, correct the date
   in a new commit before tagging. Do not change `version` unless the owner chooses a different number.
5. **Fresh-clone acceptance** at that exact commit, in a temporary directory: the offline checklist
   above, `uv build`, `scripts/verify_dist.py`, and the installed-wheel check
   (`scripts/acceptance_smoke.py`).
6. **Reproducibility**: build twice into two directories and compare SHA-256 of both artifacts.
7. **Provenance record**: run `python scripts/release_provenance.py <dist> --commit <sha> --tag vX.Y.Z`
   and keep its JSON with the release notes (artifact hashes, versions, console scripts, the Python
   that ran the check). It writes nothing and publishes nothing.
8. **Owner only. Each item is a separate approval; approving one never authorizes the next.** In order:
   1. the final changelog date and the dating commit;
   2. CI green on that exact commit, then a fresh-clone rebuild and `verify_dist.py` of that commit;
   3. the annotated tag on the verified commit (its name must equal `v` plus the package version);
   4. a TestPyPI upload and a clean install check from it;
   5. the PyPI upload of the same verified artifacts;
   6. the GitHub Release with the same verified artifacts.
   If an artifact hash differs from the verified record at any point, stop and re-verify.
9. **After publication only**: change the README install instructions in the same step, keeping the
   warning that `d2l-cli` is a different project.

## Release blockers vs. recommendations

Blockers (do not release): failing required tests or CI on the release commit; a known
exploitable high-severity security issue; broken authentication; broken packaging or
`scripts/verify_dist.py` failure; any secret, academic record or owner path in a tracked file or
artifact; a changed JSON contract; platform or institution claims the evidence does not
support; a missing or inconsistent LICENSE; failed fresh-clone validation; unverified release artifacts.
Recommendations (do not block): additional platforms, extra badges, further refactoring.

## Maintainer release checklist

1. Confirm CI is green on the exact commit (`gh run list --branch main`).
2. Confirm `version` in `pyproject.toml` is the intended release (bump it and run `uv lock` only
   if it is not), replace `(release date pending)` in `CHANGELOG.md` with the approved release
   date, and commit. Tag only after CI has passed on that exact commit.
3. In a fresh clone in a temp directory: `uv sync --locked`, the offline checklist above, then
   `uv build --out-dir <tmp>` and `python scripts/verify_dist.py <tmp>`.
4. Install the wheel into a new venv; run `d2l --version` and `d2l --help`.
5. Record SHA-256 checksums of the artifacts (`Get-FileHash`) in the release notes.
6. With owner approval: create an annotated tag `vX.Y.Z` on the verified commit and push it.
7. With separate owner approval: create the GitHub Release with the verified artifacts.

## Distribution channels (separate decisions)

- **GitHub source**: public visibility, license and protections are owner decisions.
- **GitHub Releases**: only artifacts built and inspected per the checklist above.
- **PyPI**: this project is not published. The distribution is named `d2l-student-cli` (the index name
  `d2l-cli` belongs to an unrelated project); re-verify the name's availability on the day of any upload. Confirm the
  MIT license metadata, and prefer Trusted Publishing (OIDC) from a workflow that runs only on a manually
  approved release in a protected `pypi` environment, never on an ordinary push or tag. Validate
  on TestPyPI first as its own approved step. No publishing workflow exists in this repository.
- **Standalone Windows executable**: not available.
