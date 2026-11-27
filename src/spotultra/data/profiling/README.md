# Profiling source files

Each kind of source a Fabric connection reaches has a source file here: JSON holding the questions SpotUltra asks the source, written in that source's own language (SQL for a database, paths and queries for an API). The source answers them inside Fabric, so only the answers leave it and no rows are copied. A `manifest.json` entry names, for each Fabric connection type, its source file, `slot` (the source object of the pipeline Copy step that sends each question) and whether it is `proven`.

- `shipped/` is SpotUltra's set, and none of its entries is proven. `catalog init` rewrites it, so never change it.
- A slot's `{{CONNECTION_ID}}`, `{{ISOLATION_LEVEL}}` and `{{QUERY_TIMEOUT}}` are filled by SpotUltra; any other `{{NAME}}` it holds comes from the connection's path through the entry's `path`, a pattern naming it (`SQL`: `{SERVER};{DATABASE}`). An entry whose slot holds a value no pattern gives is refused before its pipeline is made.
- An entry for files and tables Fabric reads where they are, in OneLake or through a shortcut, holds `files` instead of `source` and `slot`: patterns of the connection's path, each with the address it is read at (`read`) or the `shortcut` target that reaches it; `shipped/manifest.json` has the `AzureDataLakeStorage` entry.
- `user/` holds the files you add, with its own `manifest.json`. SpotUltra never rewrites it. For one connection type, an entry here wins over the shipped one.
- Every entry names a `structure`: what the profile of that kind of source holds. A manifest's `structures` maps each structure's name to its content folders, each with what it `holds` and the `facts` its columns keep beyond what SpotUltra reads, each with what it means; `shipped/manifest.json` defines `tabular` (`tables`, `columns`, `keys`, `relationships`, `values`). A structure of your own in `user/manifest.json` takes a name no shipped structure has, holds at least one content folder, and each folder is a kind the profiling kit keeps; `profile-source check` names any structure that breaks one of these.

## Where profiles are kept

The profiling lakehouse keeps one profile per connection, as Delta folders under `Files/profiles/<connection type>/<connection id>/`, one per content folder of the entry's structure, beside `source.json`: the connection's details, when the profile was last refreshed, whether it is complete or partial, and the version of each folder that profile is. `Files/profiles/index.json` maps each connection id to its details and folder, so a source can be found by its details. A profile counts only once `source.json` names it, so a run that stops part-way leaves the last complete profile as it was, and a refresh that ends partial over a complete profile is kept beside it as `attempt` (when, its status, its versions) while the complete one stays the stored profile. A connection's folder follows its current connection type. `spotultra connection discover` finds a stored profile before reading anything, says when it was refreshed, and uses it unless the human asks for `--refresh`.

## Adding a kind of source

When the user's source has a connection type no entry covers, or a covered one behaves differently:

1. Read the connection's type (`spotultra connection` lists the stored connections).
2. Copy the nearest shipped file into `user/` under a new name and change only what differs. Set `"extends"` to the shipped file it builds on and keep only the keys you change: `shipped/mysql.json` extends `ansi` this way, and `shipped/oracle.json` extends `unpivot_case`. For an OData service, start from `shipped/odata.json`. For a paged native JSON API see the HTTP GET protocol below. A user file may extend a shipped file or another user file.
3. Add the entry to `user/manifest.json`, copying the nearest shipped entry's `slot` and `structure` and changing only its source and dataset types and settings, with `"proven": false`. To prove a shipped entry, copy that entry into `user/manifest.json` as it is.
4. Run `spotultra profile-source check <name>` and read every rendered question. It lists each problem by file and path. SQL sampling and capped reads use row-count templates. A custom source can inherit the shipped T-SQL sample or use a shipped row-cap form. Leave sampling disabled when the source supports only percentages or another unit.

## Why the shipped files are safe to imitate

Every question they ask reads the source's catalog, its statistics or aggregates (counts, minimums, maximums), and never returns rows. A table is read whole only under a size limit, otherwise sampled or skipped, and every question carries the source's lock-free and low-priority settings where it has them. Each description says which catalog views and clauses it uses and what the source lacks. Keep a new file to the same kinds of question, and leave a measure out rather than read records to get it.

Database profiles display schema-qualified names. A backslash quotes a literal dot or backslash inside a name component. For example, `north\.zone.meter` identifies table `meter` in schema `north.zone`, while `north.zone\.meter` identifies table `zone.meter` in schema `north`. The source query uses the original schema and table identifiers.

## When a file counts as working

Before running it, ask the user for facts they already know about the source: a table's row count, a column that is never empty, a relationship that holds, and one thing that should come out wrong, such as a column with blanks or a key with orphans. Run the profile, compare the results with those facts, and show the user the comparison. The file works when the results match, the expected failure shows, and the user accepts them. Then record it:

```
spotultra profile-source proven <connection type> --approved-by-user
```

Only the user's acceptance makes an entry proven; never record it without it.

## File-defined JSON protocols over HTTP GET

Use the `json_pages` style when an existing Fabric connection can perform a **Binary Copy from HTTP** and its service exposes metadata and aggregate endpoints. The pipeline uses the registered connection for identity and credentials. Fabric must be able to reach its base URL. The connection needs only the read permissions for inventory and requested aggregates. The source definition contains no credentials. A passing definition check validates the description; it does not verify provider support, connectivity or authorization.

Put a complete definition in `profiling/user/<name>.json`. This example illustrates the grammar; substitute the provider's actual endpoints and field names.

```json
{
  "name": "service-inventory",
  "description": "Inventory and aggregate sizes from the service API.",
  "style": "json_pages",
  "sink": "binary",
  "access": "Read inventory and aggregate sizes using the existing HTTP connection.",
  "projection": "Objects and declared fields are exposed as tables and columns. Event order and nested relationships are unavailable.",
  "metadata": {
    "request": {"path": "inventory/list", "query": {"view": "schema"}},
    "items": ["data", "objects"],
    "id": ["identity"],
    "fields": {"items": ["fields"], "name": ["label"], "type": ["nativeType"]},
    "paging": {"cursor": ["page", "next"], "parameter": "after", "missing_is_end": false}
  },
  "count": {
    "when": {"path": ["capabilities", "count"], "equals": true},
    "request": {"path": "statistics/count", "query": {"object": "{id}"}},
    "value": ["data", "count"],
    "kind": "measured"
  }
}
```

Under `connectors` in `profiling/user/manifest.json`, register the connection's actual type with `{"source":"service-inventory","structure":"tabular","proven":false,"slot":{"transport":"http_get"}}`. A user entry overrides the shipped entry for its type. Keep the tables and columns content folders if choosing a custom structure. Files can inherit using the normal `extends` rules.

- **Requests.** Each request has a relative path and optional string-valued query map. Literal path segments start with a letter, digit, underscore, tilde or hyphen and may also contain dots after the first character. Absolute paths, schemes, dot segments, embedded expressions and custom transport activities are refused. The count request binds the native object ID with the complete token `{id}` as a query value or one safe path segment. Use a query binding for IDs containing separators or punctuation. Query values and opaque cursors are URL-encoded as data.
- **Inventory.** A selector is an array of exact JSON object member names; `[]` selects the current value. `items` selects an array from the page, and `id` selects a unique nonempty native string from each element. Optional `fields` selects an array within each object, then a field name and native type within each field. IDs and field names retain case and punctuation. There is no flattening by dotted name. A duplicate identity, missing required field or malformed answer makes the attempt incomplete.
- **Paging.** Omit `paging` for a single page. Otherwise, a null cursor terminates enumeration. An absent cursor terminates it only when `missing_is_end` is true. The next inventory GET adds the returned string to the configured query parameter. A repeated cursor or exceeded bound makes the attempt incomplete.
- **Measurement.** Omit `count` if the service offers no count. `when` may be true, false or a typed equality against per-object metadata. A missing capability does not enable a request. A count reply must supply a nonnegative JSON integer. Turning off the run setting `exact_row_count` skips measured count requests. Label its source meaning as `measured`, `estimated` or `declared`. An object without a count remains present with an unavailable count. Unmeasured column statistics remain unavailable. List any material loss of native semantics in `projection`. Configure only service endpoints that return inventory or aggregate facts; discovery has no fallback to reading records.
- **Bounds and persistence.** The packaged interpreter caps cursor pages, objects, fields and decoded native reply bytes. The source/run byte budgets and pipeline batch limits can lower the allowed work. The notebook checks landed reply sizes before reading them. Fabric Copy and the remote service govern bytes transferred to the landing folder. Protocol definitions cannot raise these limits. Completed facts use the normal versioned profile store. A partial refresh can leave a separate attempt beside the last complete record. A transport failure can also end discovery with an error before a result is published. Check the returned status and stored timestamp before claiming freshness.

**Independent onboarding after the engine is frozen.** Record the CLI commit and notebook digest, choose a new native API, and install just its source file and manifest entry. Run `profile-source check <name>`, then `connection discover <connection-id> --workspace <profiling-workspace-id> --refresh`. Capture the plan and use its printed continuation only with approval. Compare the native requests, replies, object and field identities, counts and unavailable facts against independent expectations. Change an opaque token on a later run, interrupt a refresh, inspect the stored versions and retry. For reuse, omit `--refresh` and accept the stored profile. Check that the service receives no further measurement calls and the pinned common files retain their digests.
