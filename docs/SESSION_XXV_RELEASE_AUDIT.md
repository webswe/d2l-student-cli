# Session XXV distribution and release audit

**Audit only. No package, release, version or tag was published or changed.**
The exact build and CI evidence for the Session XXV branch belongs in its PR.
Older [release-readiness](RELEASE_READINESS.md) and
[release-candidate](RELEASE_CANDIDATE_AUDIT.md) assessments are dated history;
the current [release process](RELEASING.md) and
[beta matrix](BETA_READINESS.md) govern the next decision.

| Area | Current source observation | Next gate |
|---|---|---|
| Package identity | `pyproject.toml` names `d2l-student-cli`, version `0.1.0`, with `d2l` and `d2l-student` entry points into `d2l_cli`. | Owner chooses a new candidate version before sharing or publishing a new artifact. |
| Index naming | Read-only PyPI checks on 2026-12-03 returned HTTP 404 for [`d2l-student-cli`](https://pypi.org/pypi/d2l-student-cli/json) and 200 for the unrelated [`d2l-cli`](https://pypi.org/pypi/d2l-cli/json). | Recheck immediately before publication; 404 does not reserve a name. Never instruct students to install the unrelated package. |
| Version and tag | Annotated `v0.1.0` tag object `b81d4d99ba676dfcd0703245a35f582f13fe6faf` targets older source commit `3fed4969091bea6209cd92d7f156732f7ea7a3be`, not the Session XXV candidate. No GitHub Release exists. | Do not move that tag or present it as the current build. Decide a distinct PEP 440 version and corresponding new tag only in a separately approved release process. |
| Platform and Python | Windows 10/11 is the documented product scope. `requires-python` is `>=3.11`; classifiers and CI explicitly cover 3.11–3.13. | Keep claims limited to verified Windows and Python versions; no macOS/Linux or 3.14 claim. |
| Licensing and attribution | Project metadata declares MIT; `LICENSE` is included. Author is `webswe`; dependencies remain separately licensed packages. | Review final third-party notices and attribution at the release candidate. |
| Distribution contents | CI builds wheel and sdist and runs `scripts/verify_dist.py` for metadata, license, entry points, forbidden files and local paths. The sdist intentionally omits tests and docs. | Inspect exact candidate artifacts and repeat-build SHA-256 hashes before any upload. |
| Installation | Windows source-preview installation uses locked `uv sync`; the browser runtime is required only for manual live login. Fresh-wheel smoke uses a separate environment. | Validate the exact candidate wheel, help, version, fictional demo and uninstall. |
| Dependencies | `uv.lock` is checked; CI exports frozen runtime dependencies and audits advisories. A wheel install resolves ranges from metadata, so versions may differ from the lock. | Repeat advisory and compatibility checks at the chosen publication date. |
| Provenance | `scripts/release_provenance.py` can record candidate hashes and source references; a hash record is evidence for human review, not a signature. | Generate and review a provenance record for the eventual approved release commit. |
| Release notes and publication | `CHANGELOG.md` has an Unreleased section; GitHub Release and package publication are absent. | Owner approves version, limitations, notes, final commit, tag, index upload and Release as separate actions. |

The version decision is the material release blocker: package metadata still
says `0.1.0` while the immutable `v0.1.0` tag identifies older source. The
owner should choose a new PEP 440 release-candidate version for any future
shared candidate, regenerate the lockfile, and only then consider a new tag.
Session XXV deliberately leaves metadata and tags untouched. Passing an
offline test suite does not establish live provider compatibility, independent
student usability or stable release readiness.
