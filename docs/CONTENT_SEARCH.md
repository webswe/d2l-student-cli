# Local content search

```text
d2l content search --course <id> [--query TEXT] [--type module|file|other ...] [--limit N] [--json]
```

Reads the course table of contents **once, exactly as `d2l content tree` does**, then filters that
tree locally. It adds no provider route, performs no recursive crawling, downloads nothing and never
follows a topic's own URL. At least one of `--query` / `--type` is required (listing everything is
`content tree`'s job). All values below are fictional.

This command depends on the shared normalization introduced with the local view filters
(`text_search.py`); it is stacked on that branch.

## Options

| Option | Meaning |
| --- | --- |
| `--course` | Numeric course id. Checked before credentials or the network are touched (exit 2). |
| `--query` | 1-100 printable characters, case-insensitive and Unicode-compatibility-folded, matched as a substring of the item's **own title** (an ancestor module's title does not match its topics). Control and bidi characters are refused (exit 2). The query is never echoed. |
| `--type` | `module`, `file` (a topic whose type identifier is `File`, the only type this CLI understands) or `other` (any other topic type; the provider's own identifier is shown). Repeatable, each at most once. |
| `--module` | Optional numeric module id (as printed by `content tree` or a `--type module` search). Searches only the items *inside* that module (the module itself is not a match); results keep their full ancestor path and absolute depth. A module that is absent, shared by several nodes, or actually a topic is refused (exit 1, after the single table-of-contents read); a malformed id is refused before credentials (exit 2). Alone, `--module` lists the module's descendants (bounded by `--limit`). Names are never used to pick a module. |
| `--limit` | 1-200, default 50. Bounds output only; `matched_count` still reports every match. |

## Module-scoped navigation

`d2l content tree --course 101 --module 55` prints one module and its descendants from the same single
table-of-contents read (`Scope: module 55 located at Week 1 > Lectures.` precedes the outline).
`--max-depth` counts from the scoped module (it is level 1) and `--max-lines` still bounds output. With
`--json` the unchanged `content_tree` object gains an additive `scope` object
(`module_id`, `ancestors[]` of `{id, title}`) and `modules` holds only the selected module; without
`--module` the output is byte-for-byte as before. In `content search --json`, `filters` gains
`module_id` and `scoped_descendant_count` only when `--module` is used; `observed_node_count` still reports
the whole tree. Scoping is local: no extra request, no topic detail, no download. An id that is not found
does not prove the module does not exist, because the listing can omit restricted items.

## Output

Text: a summary line (`4 of 9 observed item(s) match; showing 4. Completeness: unknown.`), then
`id<TAB>category<TAB>Module > Sub-module > Title` per match in **provider order** (topics before
sub-modules, as in `content tree`), then an omission line when `--limit` cut the list. A search
with no match says so and adds that the listing can omit restricted items, so it does not prove the
item does not exist.

`--json` emits `content_search` v1:

```json
{
  "schema_version": 1,
  "kind": "content_search",
  "course_id": "101",
  "completeness": "unknown",
  "observed_node_count": 9,
  "matched_count": 4,
  "returned_count": 4,
  "limit": 50,
  "filters": {"query_applied": true, "kinds": []},
  "note": "Matches are drawn from one table-of-contents read; completeness is unknown, ...",
  "results": [
    {"id": "10", "category": "file", "provider_type": "File", "title": "Reading list.pdf",
     "depth": 2, "path": ["Week 1: Reading"], "parent_module_id": "1"}
  ]
}
```

`observed_node_count` is the unfiltered number of visible modules plus topics, so a short match list
is always distinguishable from a short tree. Titles and path elements are sanitized (terminal
controls and URL-like tokens removed, bounded). Provider URLs and detail references are never
exposed. Exit `1` on a provider failure, with nothing on stdout.
