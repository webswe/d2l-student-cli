# Distribution naming and release strategy

**Status: the distribution rename to `d2l-student-cli` is applied in the source tree (owner-approved).
Nothing was published, tagged or released, and the version is unchanged.** The sections below the
"Applied" section are the original plan and rehearsal, kept as history; their present-tense wording about
`d2l-cli` describes the state *before* the rename. Facts in the plan were checked on 2026-11-29.

## Applied: the rename (owner-approved)

| Item | State |
| --- | --- |
| `[project] name` | `d2l-student-cli` (wheel `d2l_student_cli-0.1.0-py3-none-any.whl`, sdist `d2l_student_cli-0.1.0.tar.gz`) |
| Build backend | `[tool.uv.build-backend] module-name = "d2l_cli"`; the `src/d2l_cli` directory and every import are unchanged |
| `uv.lock` | the workspace package entry is `d2l-student-cli` (a one-line change) |
| Executables | `d2l` and `d2l-student`, both `d2l_cli:main` |
| Credential-store service | `d2l-student-cli`, unchanged; stored sessions are unaffected |
| Version | `0.1.0`, unchanged: the rename is not a release |
| `--version` banner | still prints the product name `d2l-cli` and the installed version (a documented output; not changed here) |
| Version lookup | tries `d2l-student-cli` first and `d2l-cli` second, and accepts a distribution only if it owns the `d2l_cli` console script, so the unrelated `d2l-cli` project can never be reported as this application |

**Upgrade note.** There is nothing published to uninstall. An existing source checkout runs `uv sync`
after pulling the rename, which replaces the old `d2l-cli` environment entry with `d2l-student-cli`.

**Index status.** Nothing is uploaded. PyPI availability of `d2l-student-cli` is a point-in-time
observation and **does not reserve the name**; only a first upload does. Re-check immediately before any
publication. Checked 2026-11-30 (UTC) against `pypi.org`: `/pypi/<name>/json` returned HTTP 404 for
`d2l-student-cli`, `d2l_student_cli`, `d2l.student.cli`, `D2L-Student-CLI` and `d2l-student`; the simple index
returned 404 for `d2l-student-cli` and `d2l-student`; `test.pypi.org` returned 404 for `d2l-student-cli`;
`d2l-cli` returned 200 (the unrelated project).

## Three different names

| Kind | Today | Where it matters |
| --- | --- | --- |
| Distribution name (the name on a package index; what `pip install` takes) | `d2l-student-cli` (was `d2l-cli`) | `pyproject.toml` `[project] name`, wheel/sdist file names, `uv.lock` |
| Import package (what Python code imports) | `d2l_cli` | `src/d2l_cli/`, every `import d2l_cli`, the entry point `d2l = d2l_cli:main` |
| Executable (what a student types) | `d2l`, and the identical alias `d2l-student` | `[project.scripts]` |
| Credential-store service name | `d2l-student-cli` | already the public name; independent of all of the above |

These can differ. The import package and the credential-store name need not change when the
distribution name does.

## What was found

1. **`d2l-cli` on PyPI is an unrelated project**: "Read-only CLI client for D2L Brightspace
   student APIs, built for AI agents", version 0.3.0 (four releases), last uploaded 2026-09-24, which
   is before this project's public beta.
2. **It also installs a `d2l` command** (its console script is `d2l = d2l.cli:cli`; its import
   package is `d2l`). It does not collide on the import package (`d2l` against `d2l_cli`), but two
   tools both providing `d2l` in one environment overwrite each other's launcher, and a student who
   runs `pip install d2l-cli` today gets that other tool, not this one.
3. **`d2l-student-cli` was not registered** (HTTP 404 on both the JSON and the simple index), and the
   JSON index also returned 404 for `d2lcli`, `d2l-student` and `d2l-brightspace-cli`. Availability is a point-in-time fact and
   must be re-checked immediately before any publication, including the case-, dot- and
   underscore-normalized forms.
4. This project is **not published**; the README says to install from source, so no user has
   installed it under the contested name from an index.

## Rehearsed in a scratch copy (outside the repository)

Changing only `[project] name` to `d2l-student-cli`:

| Step | Result |
| --- | --- |
| `uv build` | **Fails**: `Expected a Python module at src/d2l_student_cli/__init__.py`. The build backend derives the import package from the name. |
| Add `[tool.uv.build-backend] module-name = "d2l_cli"` | Builds `d2l_student_cli-0.1.0-py3-none-any.whl` and `.tar.gz` (the file names change; the import package does not). |
| `scripts/verify_dist.py` | Failed on the old script (it assumed the module equals the distribution name); **fixed in this change** to read `module-name`. |
| `uv lock` | Replaces the `d2l-cli` package entry with `d2l-student-cli`. |
| Offline suite | All 1708 tests pass. |
| `d2l --version` | Printed `d2l-cli unknown`: the version lookup hard-coded the old distribution name, and **no test noticed**. **Fixed in this change** (`app_version.installed_version`), and tests now fail if the version is `unknown`. |

So after this change the remaining rename work is mechanical and low risk.

## Recommendation

* **Distribution name:** `d2l-student-cli`. It matches the repository, the credential-store name
  and the public documentation. Register it only when the owner approves a first publication.
* **Import package:** keep `d2l_cli`. Changing it buys nothing, breaks every import in users'
  scripts and in the agent documentation, and enlarges the diff.
* **Executable:** this is the real decision. Keeping `d2l` is friendlier but collides with the
  other project in a shared environment. Options for the owner: (a) keep `d2l` and document that the
  two tools should not share an environment (`uv tool install` / `pipx` give each its own); (b)
  also ship an unambiguous alias such as `d2l-student` while keeping `d2l`; (c) rename the
  executable, which breaks every example, agent file and script that says `d2l`. Option (a)
  plus (b) is the least disruptive.

## Migration checklist (when approved)

1. Re-check name availability; record the date.
2. `pyproject.toml`: new `name`, add `[tool.uv.build-backend] module-name = "d2l_cli"`, update
   `[project.urls]` only if the repository moves. Bump the version for the first indexed release.
3. `uv lock`; commit `uv.lock`.
4. Update installation examples and the `Names` paragraph in the README, the Troubleshooting text,
   `docs/RELEASE_READINESS.md`, and the places that mention `d2l-cli` as the *distribution*
   (about 20 occurrences, mostly prose and docstrings; the product name in prose and the
   `--version` banner can stay).
5. CI: nothing else keys on the distribution name; `scripts/verify_dist.py` already handles it.
6. Upgrade behavior: a user who installed from source has no index-managed install, so there is
   nothing to uninstall; `uv sync` after pulling the rename recreates the environment. Stored
   sessions are unaffected (the credential-store name is already `d2l-student-cli`).
7. Add a short README note that the index name `d2l-cli` is a different project.
8. Build, run `verify_dist.py`, install the wheel in a clean environment, run the smoke commands;
   only then does the owner decide about publication. The release process in
   [RELEASING.md](RELEASING.md) stays owner-approved; no automation may publish.

## What this plan does not do

It does not claim the name is reserved (only a first upload reserves it), does not evaluate any
claim the other project might make over a name, and does not propose contacting its owner.

## Rehearsal on current main (2026-11-30, scratch worktree; nothing committed or published)

Availability re-checked 2026-11-30 against `https://pypi.org/pypi/<name>/json`: `d2l-student-cli`
and `d2l-student` returned HTTP 404 (unregistered); `d2l-cli` returned 200 and is the other
project (version 0.3.0, last upload 2026-09-24). A 404 reserves nothing; re-check on the day.

Applied to a disposable checkout of `main` (`ec77849`): `[project] name = "d2l-student-cli"`,
`[tool.uv.build-backend] module-name = "d2l_cli"`, and the `d2l-student` alias.

| Check | Result |
| --- | --- |
| `uv lock` / `uv lock --check` | Replaces the `d2l-cli` entry with `d2l-student-cli`; check passes. |
| `uv build` | Builds `d2l_student_cli-0.1.0` wheel and sdist (import package stays `d2l_cli`). |
| `scripts/verify_dist.py` | `OK`, 150 entries. |
| Clean-venv wheel install | Distribution `d2l-student-cli 0.1.0`; scripts `d2l` and `d2l-student` both `d2l_cli:main`; `--version` prints `d2l-cli 0.1.0` (product banner); diagnostics report `0.1.0`. |
| Credential-store service | Still `d2l-student-cli`; stored sessions are unaffected. |
| Agent instruction files | Contain no distribution name, so nothing to update. |
| Offline suite | **3 tests failed** until made name-agnostic (two hard-coded `version("d2l-cli")`; the `verify_dist` fixture assumed module == distribution name). With the name-agnostic tests on branch `chore/distribution-preparation`, the renamed tree passes 2277 tests. |

So a rename is now: edit `name`, add `module-name`, `uv lock`, update prose. The tests no longer need
to change. The `d2l-student` alias is independent of the rename and ships in the same wheel either way.

Still the owner's decisions: the distribution name, whether to publish at all, the first version
number, and whether to keep documenting `d2l` next to the alias. `playwright` is a hard runtime
dependency (used only by `auth login`); making it optional would shrink the install but changes the
install experience and is deliberately not done here.
