# Configuration

Settings ship in `src/spotultra/data/config/settings.yaml`. Four layers override them, lowest to highest:

1. `SPOTULTRA_DATA_ROOT`: another `data/` folder (guide, help text, source templates, the shipped catalog settings, the exchange data and `config/settings.yaml`).
2. The installed `settings.yaml` in the CLI's per-user folder (`auth.home`, `~/.spotultra/` as shipped, or the folder `SPOTULTRA_AUTH_HOME` names). It is written when the CLI is installed through the Spotultra MCP's `setup/cli` section and holds `mcp.data_root`, the Spotultra MCP's data folder. No other layer moves the per-user folder, because the file is read before them.
3. `SPOTULTRA_CONFIG`: a YAML file whose sections are merged over the settings, key by key.
4. `SPOTULTRA_<SECTION>_<KEY>`: one setting from the environment, for example `SPOTULTRA_MCP_DATA_ROOT`.

| Setting | Default | Purpose |
|---|---|---|
| `cloud.powerbi_xmla` | `powerbi://api.powerbi.com/v1.0/myorg` | the XMLA address a report's data source names, followed by the workspace's name |
| `auth.home` | `~/.spotultra` | the CLI's per-user folder |
| `auth.settings` | `settings.yaml` | the installed settings file in that folder |
| `mcp.data_root` | none; set at install | the Spotultra MCP's data folder (`data.data_root` in the MCP's status) |
| `mcp.catalog`, `mcp.downloads`, `mcp.server`, `mcp.tenant`, `mcp.tenant_key` | `catalog`, `downloads`, `cli`, `tenant.json`, `tenant_id` | the names in the data folder: the catalog is `<data_root>/catalog`, the `cli` server's answers `<data_root>/downloads/cli`, the saved tenant `<data_root>/tenant.json` |
| `connections.paths` | ADLS, Blob, SQL | fallback path formats for source types whose template declares no `connection:` |
| `connections.ignore` | `,1433` | fragments dropped before matching a path |

The report theme, visual vocabulary, authoring rules and naming convention are not package settings: they live in the catalog's `_settings/`, written from the package at `catalog init` and read from the catalog alone.

A command run with no `mcp.data_root`, or with a data folder that has no `catalog` folder, refuses: the CLI is not set up, and the Spotultra MCP's `setup/cli` section sets it up. The tenant is the Spotultra MCP's saved tenant, read from `tenant.json`; a command that needs the tenant id and finds no `tenant.json` refuses with a text that says to complete the MCP's setup. The CLI holds no sign-in and no tenant setting of its own.

One environment variable is not a settings key: `SPOTULTRA_WORKSPACE` overrides `workspace` in `spotultra.yaml`, and holds a workspace GUID.

## Tenant work

The CLI never signs in and never reaches the network. A command that needs the tenant returns an instruction for the Spotultra MCP and continues when it is run again with `--run-id` ([tenant work](../internals/tenant-work.md)). The texts, wait intervals, tool names and the `downloads/cli` layout it uses are data in `src/spotultra/data/exchange/`.

## Data source connections

The CLI never sends credentials and never creates connections; a missing connection is created through the Spotultra MCP under the human's authorization. When a model is deployed the CLI reads the model's data sources and the tenant's connections from the files the Spotultra MCP saved and asks the MCP to bind them. A data source is bound to the connection named by GUID, in the project's `connection` or as the one connection the catalog records for the project's data sources, with no matching by type or path; otherwise to the one shared connection matching its type and path. A source neither gives exactly one connection for stops the deploy before any refresh, with a text asking for the connection's GUID. A source template declares how its models bind (`connection: {type, path}` in `data/library/sources/<name>.yaml`); `connections.paths` is used only for source types no template declares.

Every workspace, model, report and connection is given by its GUID. The CLI does not look one up by name and knows nothing about the personal workspace: the Spotultra MCP works out whether a workspace is the personal one. The client agent obtains a GUID with the MCP's servers that find things by name.
