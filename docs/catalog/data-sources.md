# Data sources and connections

A data source is the thing a requirement needs data from: a relational database, files, an api, static or streaming data. It is one system however many connections reach it, so what is known about it is kept once.

## Layout

```
data-sources/
  mapping.json                 data-source id -> its name and, per tenant, the connection ids that reach it
  <data-source-id>/
    data-source.json           name, aliases, kind, what it is the system of record for
    raw/                       what was received about it, never modified; manifest.json as for a requirement
  connections/
    <connection-id>/
      connection.json          the connection as the service reports it, the data source it reaches, tenant, observation time, probe and profile records
      profile.md               the data as it actually is through this connection
      .spotultra/              the probe's contents, the Discovery model's definition, profile.json, the model draft
```

## Data sources

- `data-source new --name <n> --kind <k> [--no-connection] [--alias <a>] [--about <line>]` registers a source the user named, under the kind they give in their own words (relational, files, api, static and streaming are offered as suggestions). `--no-connection` marks a source whose data is entered in the model or computed by it: `mapping.json` records `no_connection: true` for it and the catalog asks it neither a connection nor a profile. A name or alias already registered is refused; a source is registered once, with aliases added to it.
- `data-source add <id|name|alias>` accepts repeated `--file <document or folder>` and `--text "<words>"` options in one call. It stores each document and transcript separately in input order. A mixed batch lists additions, duplicates and failures by input position and document path. If any item fails, the command finishes the batch and returns a nonzero exit status. An unknown name is refused and lists the known sources, because a new source is a deliberate `new`, never a side effect of a typo.

The schema of a source comes from the connection's profile, not from documents. What the documentation adds is meaning: what codes stand for, how a metric is defined, what totals the result must reconcile to. `spotultra catalog` says so when it asks the user for documentation.

## Connections

A connection is a Power BI shared connection in the user's tenant. The CLI never creates one and never enters credentials: when none reaches a data source, the connection's credential decides the route (`spotultra capabilities sources connect`): a credential that needs nothing secret typed is created through the Spotultra MCP under the human's authorization; the user's own sign-in is not a created connection but is set on the item's existing data source through the MCP, as the MCP's guidance on connections describes; otherwise the user creates and names the connection in the Power BI service and the client LLM finds it among the tenant's connections. A connection created either way is stored with `connection add`.

- `connections --tenant` lists the tenant's shared connections (GUID, name, connectivity, type, path); without `--tenant` it matches a project's deployed model's data sources to them.
- `connection add <connection-id> --data-source <ref>` stores the connection verbatim under `connections/<id>/` and adds its id to the data source's list in `mapping.json`. A connection reaches one data source. A connection already recorded under `connections/` belongs to the data source and tenant its record names: `--data-source` may be left out, a different one is refused with the recorded one named, as is a record whose data source the catalog no longer holds or whose tenant is not the saved one; when that data source is missing from `mapping.json`, its entry is restored from the records. The record's data source must be a data source folder of this catalog, by its plain name. Re-adding a recorded connection updates only the connection as the tenant reports it and its observation time, and keeps every other key the record holds, such as `probe` and `profile`. A data source missing from `mapping.json` is otherwise refused.
- `connection probe <id>` deploys a one-table model that walks what the connection can see, infers each dataset's format, picks the source template whose format matches, deletes the model and records the result in `connection.json`. One generic Power Query walker serves every connector that a shipped template binds; for any other, the probe says to write the source as M.
- `connection discover <id>` profiles what the connection can access: the probe's template (or `--template`), parameters filled from the connection's path, a Discovery model deployed and refreshed to list the source and again to profile each listed item (an item that cannot be read is reported with its error), every readable table and column profiled, then the model deleted and `profile.md` left under the connection. Running it again refreshes the profile.
- On a workspace on Fabric capacity, `connection discover <id>` profiles in Fabric instead, with the profiling kit, and keeps the profile in the profiling lakehouse, one per connection. When a stored profile can still be used ([Discovery](../internals/discovery.md)), it pauses to say when it was refreshed and whether it is complete; with the human's yes the profile under the connection is written from it, reading nothing from the source, and `--refresh` profiles the source again.
- `connection discover <id> --source-file <file>` profiles a source written as M, for any source Power Query reads: the file holds it as spotultra.yaml `source` holds it, no probe is made and no template chosen, and the profile records the source and the file's path, which `init --source-file` takes.

### Record previews

Discovery uses the catalog's `sample_rows` in `_settings/discovery.yaml`. Whole reads remain eligible within the configured budgets. For a larger SQL table the Fabric kit first tries native sampling, then a capped query against the table. For large file datasets it can select a subset of files or read a single file with a row cap. A full file profile uses all rows for column statistics. A file preview uses the catalog row limit unless the dataset has an explicit override. A count-only connection returns the inventory and counts its adapter supports.

Spark file discovery names nested datasets by their path relative to the selected folder, such as `sales/archive/orders`. A Delta table appears once, and `key=value` partitions appear under their dataset root. A mixed-format dataset folder has a separate plan entry for each recognized format, such as `orders [parquet]` and `orders [csv]`. Each entry counts and reads only its matching files. An existing preference under the bare folder name applies to the most frequent format (alphabetical first in a tie). A preference for that format’s qualified name takes precedence.

Automatic Spark file-key discovery tests combinations of two, three and four columns. The existing `profiling.options.key_pair_columns` setting controls the ranked pool for all three widths (six columns by default). Discovery considers non-null text, date and whole-number columns, including scale-zero decimals. Verified single keys and constant columns are left out of the composite pool. Exact distinct counts rule out combinations that cannot cover every profiled row, and a verified smaller key rules out its supersets in automatic discovery. Declared keys are checked separately and can be wider or use other types supported by Spark distinct comparisons. Each profile reports the composite pool, exact checks performed and number of candidate columns outside the pool. Key evidence from a preview applies to its sampled rows.

Set a file dataset preference in `_settings/discovery.yaml` under its connection ID and the dataset name shown in the discovery plan:

```yaml
file_profiles:
  "<connection GUID>":
    Sales: {mode: full}
    Forecast: {mode: preview, max_rows: 250}
```

A `full` request uses every row when the estimated read fits the available byte budget, even above the automatic whole-read cutoff. A `preview` uses the configured `sample_rows` or the dataset's positive `max_rows` override, which can be larger or smaller. An override on its own requests a preview. With no preference, discovery selects the read automatically. The plan shows the effective row limit and its origin. If the full read exceeds budget, the plan gives the estimate, available bytes and a feasible preview or the reason for a skip. Approval covers the listed reads. Use `connection discover <id> --refresh` to apply new preferences to an already collected profile.

The file planner uses the per-source and remaining run scan budgets by default. To add a memory-based scan cap, set `profiling.budget.limit_scan_by_memory: true` in `_settings/discovery.yaml`. The cap uses `profiling.budget.memory_share` of estimated Spark pool memory. A previously saved fraction takes effect only with this opt-in. When it changes a read, the approval plan shows what the scan budgets allowed, the estimated pool memory and cap, and the proposed preview or skip. If the estimate is unavailable, the plan discloses that and uses the scan budgets.

The protocol inventory has its own `profiling.budget.max_inventory_objects` setting for the number of objects it can list. File row limits and preview sizes have no effect on that count.

A Power Query source file can declare `sample_m`, a native sampling function accepting the requested row count, or `preview_page_m`, a function accepting a cursor and a remaining row count. Discovery prefers `sample_m` when both exist. A page returns `[Rows = table, Next = cursor]`. The first request receives a null cursor. Return a null continuation at the end. Discovery stops requesting pages when the configured number of rows has been collected. The normal model reads `table_m`. A preview alone cannot establish full parent-key uniqueness.

For example, for an API with offset pagination and a metadata-only listing, a connector can supply:

```yaml
preview_page_m: |
  (cursor, remaining) =>
    let
      offset = if cursor = null then 0 else cursor,
      page = Json.Document(Web.Contents(SourceUrl, [
        RelativePath = "{{Name}}",
        Query = [offset = Text.From(offset), limit = Text.From(remaining)]
      ]))
    in [Rows = Table.FromRecords(page[records]), Next = page[nextOffset]]
```

When source size is unknown, the Fabric SQL planner offers a capped preview if the source definition declares an early-stopping reader. The approval plan shows the row allowance and the unknown byte cost. Source definitions must describe the actual operation, including any view that must first materialize its input. For an unknown-size full-input reader, including the Spark file route where early stopping cannot be established, discovery retains available metadata and explains why it skipped the row measurements.

If discovery requires the service to build a full export, declare `full_export_bytes` in the source definition. Supply an estimate for all upstream discovery work, including repeated reads, or use `null` if the cost is unknown. SpotUltra compares the estimate against the per-source and total scan budgets before the first deployment or refresh. Before an affordable export, discovery explains that limiting the downloaded rows still incurs the time, compute usage and potential charges of building the entire export. It requests approval for that work. Unknown or over-budget exports stop before submission. For custom Power Query code, the connector author supplies this information.

A project's `discover` reuses the connection's profile when the project's source matches the profiled one (its template and parameters, or the source written as M), so no second Discovery model is deployed for a project. [Discovery](../internals/discovery.md) describes the profile.
