# Privacy and safe sharing

The CLI can read private academic records. **A report is not anonymous because
grade values, notes or announcement bodies were hidden.** Course names and
IDs, assignment titles, dates, status strings, board UUIDs and planning state
can still identify a student or institution. Sanitization makes text inert in
terminal and Markdown output; it does not remove identifying information.

| Artifact or command | What it may contain | Sharing guidance |
|---|---|---|
| Raw `snapshot --json --output` file | Course identifiers and names, assignments, displayed grade strings, announcement bodies, source metadata | Keep private; do not attach to public issues or commit. |
| Raw study-board revision | Imported assignment references, personal action titles, states, priorities, target dates and **notes** | Keep private; every immutable revision may retain older personal data. |
| `snapshot inspect`, full `snapshot compare`, their JSON, and other saved-record searches | Saved academic titles and identifiers; inspection can show displayed grades, and full comparison can show old/new displayed values. Body previews require an explicit option. | Treat stdout, screenshots and exported reports as private. Use `snapshot compare --summary` for a value-free digest, but review identifiers before sharing. |
| `student review`, `student packet`, `student workspace` | Course and task identifiers, titles, counts and observations. Displayed grade values are hidden unless `--show-grades` is used; raw announcement bodies are excluded. | Still private academic context; opt-in grade reports need extra care. |
| `study plan` and `study show` | Planning actions and assignment references. `study plan` hides note values by default; `--show-notes` includes them. `study show` includes notes by default; use `--hide-notes` to omit them. | Neither mode anonymizes titles, dates or manual states. |
| `study compare`, `study history`, `study find` | IDs, titles, revision metadata and changes; comparison omits note values. | Treat as personal planning data. Hashes do not authenticate a board author. |
| Explicit `--output` reports | Exactly the same sensitive content as the chosen stdout format, published only to a new named file. | Avoid shared, synced and repository folders unless intended. A safe exporter does not make report content public-safe. |
| `diagnostics`, `guide`, and fixed error codes | Local version/dependency/configuration status or inert command templates; no academic record body or session secret by design. | Share only the needed error code and CLI version. Do not paste full environment details. |

For help, report the command name, fixed `error:` code, `d2l --version`, and a
fictional reproduction. Do **not** send cookies, tokens, browser data, raw
provider responses, authenticated URLs, real files, absolute paths, terminal
transcripts or screenshots. A successful saved-file load verifies only the
local schema; it does not verify institutional origin or complete provider
coverage. See [troubleshooting](TROUBLESHOOTING.md) and the
[fictional demonstration](../examples/fictional/README.md) for safe examples.
