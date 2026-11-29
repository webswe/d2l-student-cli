# Security regression audit and release-security review

Audit of the public CLI's trust boundaries (J1) and of its release pipeline (J4), with the test
that pins each result. Everything here is offline: fictional data, in-memory doubles, no
credential store, no network, no live Brightspace request. Date of review: 2026-11-29.

**Outcome: no exploitable defect was found.** Every item below was probed adversarially before it
was recorded; items that looked suspicious but did not reproduce are listed as such so they are
not re-reported.

## J1. Trust boundaries

| Boundary | What was tried | Result | Pinned by |
| --- | --- | --- | --- |
| Base origin (`D2L_CLI_BASE_URL`) | 31 hostile forms: cleartext, userinfo, `@` and backslash tricks, bad ports, trailing dot, encoded paths, full-width and zero-width characters, IDN, bracketed IPv6, whitespace/NUL | All refused with a fixed message that never echoes the value; accepted forms are canonicalized | `tests/test_trust_boundaries.py` |
| Course / topic identifiers | Non-ASCII digits, empty, over-long, separators | Refused before credentials or network (exit 2) | existing tests; content and syllabus commands extended on the content-navigation branch |
| Provider strings in the terminal | Escape and OSC sequences, bidi and zero-width controls, over-long text, URL-like tokens | Removed or bounded in every text renderer (static review of every `typer.echo` that interpolates data, plus the parser fuzzing recorded on the provider-reliability branch, `docs/RELIABILITY.md` there) | `tests/test_cli_help_and_output_safety.py`, matrix tests |
| Provider strings in Markdown | 47 payloads (headings, lists, tables, code fences, setext rules, links, images, reference definitions, autolinks, raw HTML, entities, footnotes, hard breaks, bidi) placed in every course, assignment, grade and announcement field | Each report is parsed with a CommonMark parser with raw HTML **enabled**: no link, image, HTML, code, quote, table, rule or emphasis node, and the block structure equals that of a benign report | `tests/test_markdown_security.py` (the detector is itself shown to flag a naive renderer) |
| Deserialization | Stored-session JSON with wrong shape, version, origin, oversize, control characters; provider JSON with `NaN`/`Infinity`, 100 000-deep nesting | Fail closed with fixed codes; `NaN` and depth are refused | `tests/test_session_store.py`, `tests/test_http_client_boundary.py`, matrix tests |
| Local file output | `--output`, the Agent generator | Exclusive creation, no overwrite, link and reserved-name refusal (see the report-export branch) | `tests/test_agent_integration.py` here; export tests on the export branch |
| Subprocess invocation | AST scan of the whole package | `subprocess` is used in exactly one place, the optional snapshot adapter: list arguments, no shell, finite timeout, fixed subcommand. No `eval`, `exec`, `pickle`, `marshal`, `ctypes` or `yaml` anywhere | `tests/test_trust_boundaries.py` |
| Exceptions | Hostile text through every provider parser | Only typed errors are raised, and no private text appears in a message | matrix tests |
| Distribution metadata | Wheel and sdist contents | No tests, scripts, browser state or secrets ship; license present; console script is `d2l_cli:main`; new: no concrete user path or personal email in any shipped text file | `scripts/verify_dist.py`, `tests/test_verify_dist.py` |

### Investigated and not reproduced

* **Current-directory executable hijack of the snapshot adapter.** `run_snapshot` launches the
  bare name `d2l`. On Windows `CreateProcess` historically searches the current directory. A
  harmless planted `d2l.exe` in the working directory was **not** executed under the Windows 11
  interpreters tried (CPython 3.11, 3.12, 3.13 and 3.14). No change was made. If a future Python
  or Windows build changes this, the fix is to resolve the executable from absolute `PATH` entries
  and pass the absolute path.
* **Rich tracebacks with local variables.** They would show a session header held in a local
  variable, but `typer>=0.27.2` defaults `pretty_exceptions_show_locals` to `False`, which is the
  floor this project requires.
* **Loopback and private addresses as a base origin.** `https://localhost` and IP literals are
  accepted. The configured origin is chosen by the user's own environment, and a stored session is
  bound to the exact origin it was created for, so a different site never receives it. This is
  recorded as a design property, not a defect; blocking non-public hosts would also block local
  test deployments and is an owner decision, not an engineering fix.
* Cosmetic origin quirks, harmless: an empty DNS label (`school..example.edu`) and full-width port
  digits are normalized rather than refused; internationalized (non-ASCII) host names are refused,
  which means an institution that uses one cannot be configured.

## J4. Release pipeline review

| Area | Finding |
| --- | --- |
| Workflow permissions | `contents: read` for the whole workflow; no job elevates; no secrets or deployment credentials anywhere; `persist-credentials: false` on every checkout. Unchanged. |
| Action provenance | Every action is pinned by full commit SHA with the version in a comment; Dependabot proposes SHA bumps only, reviewed by hand. Unchanged. |
| Dependency provenance | `uv.lock` is hash-locked and CI runs `uv lock --check`; CI audits the exported runtime requirements against the PyPI advisory database. Re-run locally on 2026-11-29 for the current lock **and** the lock with both open Dependabot updates: no known vulnerabilities. |
| Package verification | `scripts/verify_dist.py` checks forbidden files, console script, metadata and license. **Added:** it also fails on a concrete local user path or a non-reserved email address in any shipped text file, and reads the import package from `[tool.uv.build-backend] module-name` so a future distribution rename does not break it. |
| Reproducibility | The changelog already claims reproducible builds. Two consecutive local builds produced byte-identical wheel and sdist (SHA-256 `63cca049...`, `7a3e6a46...`). **Added:** a CI step builds a second time and fails on any hash difference. Evidence for the step is the equivalent PowerShell run locally; no Actions run of the new step exists yet. |
| Release automation | None exists and none was added: no publish step, no tag creation, no release workflow, no token. `docs/RELEASING.md` keeps publication owner-approved. |
| Source metadata | Author, license (`MIT`), project URLs and the `d2l_cli:main` entry point match `pyproject.toml`. |
| Security reporting | `SECURITY.md` gives a private reporting path and asks reporters not to post credentials or records. Unchanged. |
| Name collision | The index name `d2l-cli` belongs to an unrelated project that also installs a `d2l` command. See [DISTRIBUTION_NAMING.md](DISTRIBUTION_NAMING.md); the README now warns against `pip install d2l-cli`. |

Not done, deliberately: no branch protection or repository permission change, no deployment
credential, no automatic publication, no rename.
