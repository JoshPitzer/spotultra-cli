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
- **Paging.** Omit `paging` for a single page. Otherwise, a null cursor terminates enumeration. An absent cursor terminates it only when `missing_is_end` is true. The next inventory GET adds the returned string to the configured query parameter. A repeated cursor or exhausted read budget makes the attempt incomplete.
- **Measurement.** Omit `count` if the service offers no count. `when` may be true, false or a typed equality against per-object metadata. A missing capability does not enable a request. A count reply must supply a nonnegative JSON integer. Turning off the run setting `exact_row_count` skips measured count requests. Label its source meaning as `measured`, `estimated` or `declared`. An object without a count remains present with an unavailable count. Unmeasured column statistics remain unavailable. List any material loss of native semantics in `projection`. Configure only service endpoints that return inventory or aggregate facts; discovery has no fallback to reading records.
- **Bounds and persistence.** Discovery follows progressing inventory pages until the source returns its terminal cursor. The configured source and total scan-byte budgets govern the cumulative landed replies. The existing row budget limits admitted inventory rows. The pipeline batch byte and question budgets govern dispatch. Set an optional positive integer `profiling.budget.request_bytes` in the catalog discovery settings for a lower per-request byte limit; without it the configured batch byte budget applies. A provider-specific binding can validate a documented restriction of its transport. The notebook checks landed reply sizes before reading them. Fabric Copy and the remote service govern bytes transferred to the landing folder. Protocol definitions cannot raise these limits. Completed facts use the normal versioned profile store. A partial refresh can leave a separate attempt beside the last complete record. A transport failure can also end discovery with an error before a result is published. Check the returned status and stored timestamp before claiming freshness.

**Independent onboarding after the engine is frozen.** Record the CLI commit and notebook digest, choose a new native API, and install just its source file and manifest entry. Run `profile-source check <name>`, then `connection discover <connection-id> --workspace <profiling-workspace-id> --refresh`. Capture the plan and use its printed continuation only with approval. Compare the native requests, replies, object and field identities, counts and unavailable facts against independent expectations. Change an opaque token on a later run, interrupt a refresh, inspect the stored versions and retry. For reuse, omit `--refresh` and accept the stored profile. Check that the service receives no further measurement calls and the pinned common files retain their digests.

## Reviewed distribution adapters

A release adapter supplies source-specific request construction, continuation and decoding when the catalog-only JSON grammar does not fit. Install it as a reviewed member of the SpotUltra distribution on both the CLI and Fabric hosts. The shared notebook stays identical when a release gains an adapter. User catalogs select an installed ID and validated settings. The loader resolves a single Python module inside the installed first-party drivers directory. Module contents, paths, Python callbacks, arbitrary SQL and transport expressions are outside the catalog interface.

### Authoring and installation

1. Add `src/spotultra_source_adapters/drivers/<adapter_id>.py` to the distribution. Use lowercase letters, digits and underscores, starting with a letter. Include all source-specific executable logic in this file so its digest identifies its behavior. Review it with the normal product release. The adapter runs as trusted code in Fabric and must use only its data inputs. The common engine owns I/O. Keep operations read-only, validate options and build fixed operation shapes. A POST handler must be a provider-supported read, including its body. Use the provider's read-only identity or equivalent restricted operation grant.
2. Build the distribution wheel (`python -m pip wheel --no-deps .`). Install the exact reviewed wheel in the operator’s CLI environment. In the dedicated profiling workspace, upload the wheel as a custom library in a Microsoft Fabric Environment, include the adapter’s reviewed library dependencies, publish it and wait for publishing to succeed. Under workspace settings → Data Engineering/Science → Spark settings → Environment, select that published environment as the workspace default. Start a fresh Spark session. The kit deploys its notebook with workspace-default settings and its pipeline runs that notebook in the profiling workspace. The production notebook performs no inline package installation. Configure this once for each intended profiling workspace. Record the environment ID, the reviewed wheel SHA-256, driver member digest and runtime member digest. [Fabric environments](https://learn.microsoft.com/en-us/fabric/data-engineering/create-and-use-environment)
3. Create a declarative file in the user profiling directory with `name`, `description`, `style: "release_adapter"`, `adapter`, `options`, `sink`, `access` and `projection`. Register it for the actual connector type in the user manifest. HTTP uses `"sink":"binary"` and `"slot":{"transport":"managed_http"}`. SQL Server uses `"sink":"parquet"`, `"slot":{"transport":"managed_sql"}` and the shipped connection path pattern `"{SERVER};{DATABASE}"` for SQL or AzureSqlDatabase. The package supplies the Copy activity and binds the real connection. Use a compatible connection with permissions on the specific endpoints or catalog views.
4. Run `profile-source check <name>`. Check the initial request, methods, adapter ID, access description and digest. Run ordinary `connection discover <connection-id> --workspace <profiling-workspace-id> --refresh`. Follow the printed authorization and measurement continuations. In the Spark-produced result, run state and completed store record, `adapter_runtime` reports the installed driver member, its SHA-256, interface number, runtime SHA-256 and transport. Compare those hashes with the two members inside the reviewed wheel. Missing or mismatched release code prevents a source request. Preserve the planning-stage result and pipeline job ID for live binding evidence. An environment installation alone does not prove that discovery ran the module.

### Version 1 adapter interface

| Member | Contract |
|---|---|
| `INTERFACE`, `TRANSPORT`, `METHODS`, `COUNT_KIND` | Interface version 1. Transport names an installed reviewed binding. Methods map `inventory` and `row_count` individually to reads the binding supports. The built-in HTTP and SQL Server bindings support GET/POST and SELECT respectively. Count meaning is `measured`, `estimated` or `declared`. |
| `validate(options)` | Validate the entire options mapping on both hosts. Raise ValueError for unsupported configuration. |
| `request(options, kind, identity, cursor)` | Return a read request. Initial inventory receives None for cursor. Later inventory receives exactly the previous page’s opaque token. A count receives its native string identity. HTTP accepts safe relative path segments, optional string-valued query parameters and a JSON body for POST. SQL accepts a read-only query constructed by the reviewed driver. Preserve native identity when binding data. |
| `inventory(options, raw)` | Decode bounded native bytes and return an iterable of objects and the next nonempty string cursor, or None at the end. Each object has exactly `id` (nonempty native string), `fields` (native field-name to native type mapping) and `countable` (boolean). Implement source-specific capability rules here. Detect duplicate source field names before building the mapping. |
| `count(options, raw)` | Interpret the native aggregate response and return a nonnegative integer. Decoding decimal text or another native format belongs here. Raise ValueError on missing or malformed facts. |

The common engine checks the actual serialized request, configured budgets, response size, unique identities and fields, and cursor progress. It retains the approved requests, active release identity and read settings in the plan. Unknown capabilities and failed counts remain distinguishable from zero. Readable count values may have provider-side costs that Fabric cannot estimate. A supported connector and its authentication must exist on the execution host; a fundamentally different transport needs its own reviewed managed binding.

### SQL Server schema catalog example

The distributed `sql_server_schema_catalog` adapter uses SELECT on `sys.schemas` and `sys.tables` with the existing SQL connection. It exposes one catalog per visible schema, whose rows represent visible tables. The count is a table total within that schema. The native replies are the managed Copy’s Parquet bytes; install PyArrow in the Spark environment if the runtime does not already include it. The adapter reads the catalog in one query by default; an optional positive integer `options.page_size` requests keyset paging. This opt-in example has no effect on ordinary SQL registrations.

```json
{"name":"schema_catalog","description":"Visible SQL Server schemas and their table totals","style":"release_adapter","adapter":"sql_server_schema_catalog","options":{},"sink":"parquet","access":"Read SQL Server catalog metadata through this connection","projection":"Each projected row denotes one visible table in a schema; no table data is sampled."}
```

Use an isolated catalog with `{"source":"schema_catalog","structure":"tabular","path":"{SERVER};{DATABASE}","proven":false,"slot":{"transport":"managed_sql"}}` under the actual SQL connector key. The fixture under `tests/fixtures/release_adapters/station_archive.py` illustrates a separate HTTP service with opaque continuation, a native tab-separated inventory, capability membership and a POST aggregate returning decimal text. Its test installs that additional file and registration after computing the common notebook digest.

### Adding a managed transport binding

Install a reviewed single-file module in `src/spotultra_source_adapters/bindings/<binding_id>.py` in the same distribution on both hosts. The driver selects its ID through `TRANSPORT`. The catalog selects the driver and the binding's declared registration slot. The shared runtime discovers drivers and bindings by installed ID. A new binding for a supported Fabric Copy source needs no new common dispatch, pipeline template, catalog rule or notebook cell. The runtime receipt includes `binding_member` and `binding_sha256` alongside the driver identity. A change to either member invalidates reuse.

| Binding member | Version 1 contract |
|---|---|
| `INTERFACE`, `SLOT`, `SINK`, `READS` | Declare interface 1, the catalog transport slot name, the existing binary or Parquet landing format and a nonempty set of read operations. A driver can use only these operations. |
| `connection_path(connector_kind)` | Validate the Fabric connection type when the host requires a specific connector. Return the exact permitted path pattern or None. The registered mapping must match this result. |
| `encode(method, target, cursor)` | Validate the driver’s read target against the provider’s read grammar. Return a dict of string-valued Copy item fields and the encoded request bytes whose length the engine must check. Count every variable part of the provider request. Reject unsafe paths, unsupported request forms and embedded credentials. The engine reserves name, file and binding_phase, and independently checks the actual serialized pipeline batch. |
| `copy_source(connector_kind, method, templates)` | Return a fresh Fabric Copy **source** object including datasetSettings and the expressions that consume the encoded fields. The common compiler binds the selected connection, supplies the lakehouse sink, and controls activity order, authorization and the inventory/measurement branch. Leave linked services, connection references, credentials and sinks out of the returned object. Reviewed modules must not perform independent network or filesystem operations to service a request. |

The included HTTP binding can forward a returned cursor through one of the paging headers `X-Page-Token`, `X-Next-Cursor` or `X-Continuation-Token`. Return `headers` alongside the relative path and query, with the original cursor as the value. The binding rejects control characters and other header names. Copy supplies the connection’s credentials. The regression control in tests/fixtures/release_bindings/sftp_files.py shows another binding using an SFTP single-file read, two provider-specific item fields and native binary replies.

This interface targets connectors that Fabric can execute as managed Copy source reads through the selected connection, with bounded replies landed in the supported formats. Provider reachability, connection configuration and read permissions remain deployment prerequisites. A service requiring a persistent socket or a host with no managed connector needs a separately supported host facility or bridge. A new profile fact meaning also requires a common model decision.

For independent verification, pin the core commit and notebook digest, add only a binding module, driver module and catalog registration, rebuild the wheel, and compare common wheel members. Drive discovery through the printed plan and approval and compare native requests, readback, terminal failures and reuse against independent expectations. Confirm both installed member hashes in the notebook receipt.
