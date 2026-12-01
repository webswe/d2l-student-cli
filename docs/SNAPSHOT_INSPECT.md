# Offline snapshot inspection

`d2l snapshot inspect SNAPSHOT.json` lets you explore **one** previously saved `d2l snapshot --json`
export without signing in. It is a targeted viewer (course, source, search, limit), not a JSON
pretty-printer. For differences between two exports see [SNAPSHOT_COMPARE.md](SNAPSHOT_COMPARE.md).

```text
d2l snapshot --json > snap.json          # saved earlier (UTF-8; PowerShell `>` writes UTF-16)
d2l snapshot inspect snap.json --course BIO200 --source assignments --search research
```

To trace one record you found here across several snapshots, pass its `id` to
[`snapshot timeline`](SNAPSHOT_TIMELINE.md) with the same `--course` and `--source` (assignments or announcements).

## Offline contract

The command reads only the file you name. It makes no network request, never opens Credential Manager,
loads no browser session, requests no login, never builds a provider service, does not modify the file and
writes nothing unless you pass `--output` (the existing exclusive, no-overwrite report export). Tests make
sockets, configuration, authentication and every service builder fail if touched.

The file is loaded with the same bounded loader and validator as `snapshot compare`, which is unchanged:
regular non-link file, at most 5 MiB, UTF-8 (a BOM is accepted, UTF-16 is refused with a hint), strict JSON
(`NaN`/`Infinity` refused), schema version 1, at most 100 courses and 50,000 records, records must belong to
their course, and another d2l-cli view (a document with a `kind`) is rejected. Failures are fixed codes
(`cannot inspect: <code>`, exit 1) and never include the path or file content.

## Options

| Option | Meaning |
| --- | --- |
| `SNAPSHOT.json` | The saved export. |
| `--course` | Repeatable (at most 20). Exact **local** match on course id, code or name (case-folded); no partial matching and no provider lookup. A value that matches nothing exits 1 without echoing it. |
| `--source` | `assignments`, `grades` or `announcements`, repeatable. Default: all three. |
| `--search` | 1-100 printable characters, case-insensitive and Unicode-folded. Matches assignment names, grade labels and announcement titles or bodies **in the file only**. |
| `--limit` | 1-500, default 100. Bounds shown records; `matched_record_count` reports all. |
| `--show-body-previews` | Also show a bounded (300 characters), sanitized preview of matching announcement bodies. Off by default. |
| `--summary` | Text/Markdown only (`--json` is refused with exit 2, before the file is read). Prints a concise digest instead of records: courses in the file and selected; per selected source how many courses were read ok, failed or not requested, in how many the saved completeness is unknown, and the saved and matching record counts; records filtered out by `--search` and omitted by `--limit`; and the failed sources (at most 20 listed). It describes the saved file only, never Brightspace's current state, and a failed or not-requested source is not an empty one. Honors `--course`, `--source`, `--search`, `--limit` and `--output`. |
| `--format text\|markdown`, `--json`, `--output PATH` | Text (default) or Markdown, the versioned JSON, and the secure exclusive export (no overwrite, `.json`/`.md`/`.txt`). |

Invalid options exit 2 before the file is read.

## Source states

Each selected source of each selected course is reported as exactly one of:

* **read ok** with a record count (zero is a real zero) and its saved completeness evidence
  (`unknown` unless the file carries stronger evidence);
* **read failed when saved** with the saved fixed error code - not the same as empty;
* **not requested when the snapshot was taken**.

Records of a failed or not-requested source are never shown, even if the file contains some. Records omitted
by `--limit` are reported as such. A result with no matches says only that the saved file has none; it says
nothing about Brightspace's current state.

## Output safety and privacy

Everything printed comes from an untrusted file: text is sanitized to single bounded lines, URLs are
removed, control and bidi characters are stripped, and Markdown is escaped (no raw HTML or links). Announcement
bodies are searched but not printed by default; `detail_reference` and any provider URL are never read.
Grade items have no provider identity: only their **saved position** is shown, labeled as not an identity,
and duplicate labels stay separate. Saved snapshots are sensitive academic records; an exported report
inherits the folder's permissions on Windows.

## JSON (`snapshot_inspection`, `schema_version` 1)

`kind`, `offline: true`, `current_state_verified: false`, `snapshot` (`generated_at`, `partial`,
`requested_sources`, `course_count`), `filters` (`courses_selected`, `sources`, `search_applied`, `limit`,
`show_body_previews`; the search text is not echoed), `matched_record_count`, `returned_record_count`,
`omitted_by_limit`, `note`, `courses[]` (`course` `{id, code, name}` and `sources` mapping each selected
source to `status`, `completeness`, `error_code`, `record_count`, `matched_count`; counts are `null` unless
`status` is `success`) and `records[]` in file order (course, then source, then saved record order):

* assignment: `course`, `source`, `id`, `title`, `due_date`, `due_date_recognized`, `submission_status`, `score`;
* grade item: `course`, `source`, `position`, `title`, `displayed_grade`, `displayed_points`, `displayed_weight`;
* announcement: `course`, `source`, `id`, `title`, `body_present`, `matched_in` (`title`/`body`, only with
  `--search`) and, only with `--show-body-previews`, `body_preview`.

Due dates are the provider-displayed wall-clock strings saved in the file; no overdue, due-today or late
status is derived. Displayed grade strings are not official grade calculations.

## Limits

A snapshot is only as complete as the read that produced it (page-boundary evidence at best, never verified
provider totals). Course selection is by exact saved text, so a course renamed since the snapshot is found by
its saved name. Validation of a file proves its shape, not that it is authentic or current.
