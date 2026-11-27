# Data sources and connections

A data source is the thing a requirement needs data from: a relational database, files, an api, static or streaming data. It is one system however many connections reach it, so what is known about it is kept once.

## Layout

```
data-sources/
  mapping.json                 data-source id -> the connection ids that reach it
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
- `data-source add <id|name|alias> --file <path>` or `--text "<words>"` stores what the user handed over about it, same record as a requirement's raw. An unknown name is refused and lists the known sources, because a new source is a deliberate `new`, never a side effect of a typo.

The schema of a source comes from the connection's profile, not from documents. What the documentation adds is meaning: what codes stand for, how a metric is defined, what totals the result must reconcile to. `spotultra catalog` says so when it asks the user for documentation.

## Connections

A connection is a Power BI shared connection in the user's tenant. The CLI never creates one and never enters credentials: when none reaches a data source, the connection's credential decides the route (`spotultra capabilities sources connect`): a credential that needs nothing secret typed is created through the Spotultra MCP under the human's authorization; the user's own sign-in is not a created connection but is set on the item's existing data source through the MCP, as the MCP's guidance on connections describes; otherwise the user creates and names the connection in the Power BI service and the client LLM finds it among the tenant's connections. A connection created either way is stored with `connection add`.

- `connections [--name <text>] [--type <type>] [--details <text>]` searches the tenant's shared connections.
- `connection add <connection-id> --data-source <ref>` stores the connection verbatim under `connections/<id>/` and adds its id to the data source's list in `mapping.json`. A connection reaches one data source. A connection already recorded under `connections/` belongs to the data source and tenant its record names: `--data-source` may be left out, a different one is refused with the recorded one named, as is a record whose data source the catalog no longer holds or whose tenant is not the saved one; when that data source is missing from `mapping.json`, its entry is restored from the records. The record's data source must be a data source folder of this catalog, by its plain name. Re-adding a recorded connection updates only the connection as the tenant reports it and its observation time, and keeps every other key the record holds, such as `probe` and `profile`. A data source missing from `mapping.json` is otherwise refused.
- `connection probe <id>` deploys a one-table model that walks what the connection can see, infers each dataset's format, picks the source template whose format matches, deletes the model and records the result in `connection.json`. One generic Power Query walker serves every connector that a shipped template binds; for any other, the probe says to write the source as M.
- `connection discover <id>` profiles what the connection can access: the probe's template (or `--template`), parameters filled from the connection's path, a Discovery model deployed and refreshed to list the source and again to profile each listed item (an item that cannot be read is reported with its error), every readable table and column profiled, then the model deleted and `profile.md` left under the connection. Running it again refreshes the profile.
- On a workspace on Fabric capacity, `connection discover <id>` profiles in Fabric instead, with the profiling kit, and keeps the profile in the profiling lakehouse, one per connection. When one is stored it pauses to say when it was refreshed and whether it is complete; with the human's yes the profile under the connection is written from it, reading nothing from the source, and `--refresh` profiles the source again.
- `connection discover <id> --source-file <file>` profiles a source written as M, for any source Power Query reads: the file holds it as spotultra.yaml `source` holds it, no probe is made and no template chosen, and the profile records the source and the file's path, which `init --source-file` takes.

A project's `discover` reuses the connection's profile when the project's source matches the profiled one (its template and parameters, or the source written as M), so no second Discovery model is deployed for a project. [Discovery](../internals/discovery.md) describes the profile.
