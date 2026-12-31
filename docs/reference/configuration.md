# Configuration

Settings ship in `src/spotultra/data/config/settings.yaml`. Four layers override them, lowest to highest:

1. `SPOTULTRA_DATA_ROOT`: another `data/` folder (guide, help text, source templates, the shipped catalog settings, the exchange data and `config/settings.yaml`).
2. The installed `settings.yaml` in the CLI's per-user folder (`auth.home`, `~/.spotultra/` as shipped, or the folder `SPOTULTRA_AUTH_HOME` names). `spotultra catalog init --data-root <folder>` writes it when the CLI is installed through the Spotultra MCP's `setup/cli` section; it holds `mcp.data_root`, the Spotultra MCP's data folder, and the command keeps the file's other settings and its comments (a file it cannot edit in place is rewritten without its comments). When the file is a symbolic link, the command writes the file the link points to and keeps the link; it refuses a link to a missing file. It records the folder before it writes the catalog, so a failed `catalog init` leaves the folder recorded and running `spotultra catalog init` again completes it. The command refuses when layer 3 or 4 sets a different data folder, since that would hide the recorded one. Only `SPOTULTRA_AUTH_HOME` and the `auth` section of layer 1's `config/settings.yaml` move the per-user folder; `SPOTULTRA_CONFIG` and the installed file itself cannot, because the folder is found before they are read.
3. `SPOTULTRA_CONFIG`: a YAML file whose sections are merged over the settings, key by key. When it names a file that is missing, unreadable, not YAML or not a mapping of sections, every command stops with an error that names the file.
4. `SPOTULTRA_<SECTION>_<KEY>`: one setting from the environment, for example `SPOTULTRA_MCP_DATA_ROOT`.

| Setting | Default | Purpose |
|---|---|---|
| `cloud.powerbi_xmla` | `powerbi://api.powerbi.com/v1.0/myorg` | the XMLA address a report's data source names, followed by the workspace's name |
| `auth.home` | `~/.spotultra` | the CLI's per-user folder |
| `auth.settings` | `settings.yaml` | the installed settings file in that folder |
| `mcp.data_root` | none; set at install | the Spotultra MCP's data folder (`data.data_root` in the MCP's status) |
| `mcp.corpus` | `_operations` | the installed corpus in the data folder. The CLI reads its profiler, report templates and shared files from `<data_root>/_operations/cli`. `SPOTULTRA_CORPUS_ROOT` names another corpus folder, as it does for the MCP |
| `mcp.location` | the MCP's state folder | where the CLI finds the data folder before `mcp.data_root` is recorded: the `data-location.json` the MCP's setup writes, in `SPOTULTRA_HOME` when it is set |
| `mcp.catalog`, `mcp.downloads`, `mcp.server`, `mcp.tenant`, `mcp.tenant_key` | `catalog`, `downloads`, `cli`, `tenant.json`, `tenant_id` | the names in the data folder: the catalog is `<data_root>/catalog`, the `cli` server's answers `<data_root>/downloads/cli`, the saved tenant `<data_root>/tenant.json` |
| `navigator.horizontal`, `navigator.vertical` | `0`, `1` | the Power BI page navigator orientation values written for a navigation slot that `report-template new --example` lays out across or down |

The report theme, visual vocabulary, authoring rules and naming convention are not package settings: they live in the catalog's `_settings/`, written from the package at `catalog init` and read from the catalog alone.

A command run with no `mcp.data_root`, or with a data folder that has no `catalog` folder, refuses: the CLI is not set up, `spotultra catalog init --data-root <folder>` sets it up, and `spotultra doctor` checks it. The tenant is the Spotultra MCP's saved tenant, read from `tenant.json`; a command that needs the tenant id and finds no `tenant.json` refuses with a text that says to complete the MCP's setup. The CLI holds no sign-in and no tenant setting of its own.

One environment variable is not a settings key: `SPOTULTRA_WORKSPACE` overrides `workspace` in `spotultra.yaml`, and holds a workspace GUID.

## Tenant work

The CLI never signs in. A command that needs the tenant calls the Spotultra MCP's `spotultra/cli` tools itself, through the endpoint the running MCP publishes in `spotultra-data/endpoints/cli/` ([tenant work](../internals/tenant-work.md)). The texts, wait intervals, tool names, protocol names and the endpoint layout it uses are data in `src/spotultra/data/exchange/`.

## Network access from an assistant sandbox

The MCP connection uses Python's standard HTTP proxy configuration, including `http_proxy` / `HTTP_PROXY` and `no_proxy` / `NO_PROXY`. Without a configured proxy it connects directly. A configured proxy receives the local endpoint's authentication header as well as its requests, so use the trusted proxy supplied by the assistant environment.

For Codex environments with the command network proxy enabled, allow the exact host published in the MCP endpoint (normally `127.0.0.1`) in the active network policy. This permits sandboxed commands to reach that host, across the MCP's changing listener ports. It is not an executable-specific grant. The CLI must inherit Codex's HTTP proxy settings, and the effective proxy bypass list must not exclude the endpoint host. A bypass entry would send the request directly and can leave it blocked by the sandbox. Preserve unrelated bypass entries. The CLI does not retry a proxy refusal using a direct connection.

MCP uses HTTP POST, which Codex proxy `limited` mode rejects. For a named permission profile, `network.mode = "full"` permits those methods while the host allowlist continues restricting destinations. This changes the allowed methods for other destinations already approved in the profile as well.

A host rule is enforced only while Codex's command network proxy is active and command network access is enabled. Managed policy can prevent a user grant. Verify the connection from a fresh sandboxed session using the MCP setup guide's read-only check; a successful check outside the sandbox does not establish sandbox access. See the [Codex configuration reference](https://developers.openai.com/codex/config-reference/).

## Sources of a model project

`spotultra.yaml` holds one `source:` (a template with `params`, or the M keys) or, for several data sources, `sources:`, a map from a short name (letters and digits, starting with a letter) to what `source:` holds. The first source keeps the names a single source has: its expression is `Source` and its parameters are named as the template declares them. Every other source NAME has the expression `NAME_Source` and parameters `NAME_<parameter>` (`source.qualified` in `data/project/spec-keys.yaml`); its `source_m`, `list_m`, `table_m` and `freshness_m` are rewritten to those names (free identifiers only). A model.yaml `source:` table reads the first source; `from_source: NAME` makes it read source NAME, with every key a `source:` table takes. Each source's expressions are added to the model only when a table reads it. `source:` and `sources:` together are refused.

## Data source connections

The CLI never sends credentials and never creates connections; a missing connection is created through the Spotultra MCP under the human's authorization. When a model is deployed the CLI reads the model's data sources and the tenant's connections from the files the Spotultra MCP saved and asks the MCP to bind them. The model's data sources are the item connections the MCP's `read_data_sources` files as `data-sources/connections.json` under the model, each with the type and path the bind takes; the CLI sends each one's type and path unchanged and composes none. A data source is bound, with no matching:

- to the connection its entry in the project's `connections` names, an entry being `{type, path, connection}` with the type and path exactly as `spotultra connections` prints them and the connection's GUID;
- when the model has a single data source and no entry for it, to the connection the project's `connection` names, or the one connection the catalog records for the project's data sources.

A multi-source project (`sources:` in spotultra.yaml) has one `connections` entry per source, written by `init --requirement` from each data source's connection, so each source's data source binds to its own connection.

Otherwise it is matched against the tenant's connections: the one connection with the same type and the same path, ignoring case and a trailing `/`, is bound, whatever its connectivity. A data source with no such connection or with several, or whose named connection the tenant does not list, stops the deploy before any refresh, with a text that shows its type and path and asks for an entry in `connections` with the connection's GUID.

Every workspace, model, report and connection is given by its GUID. The CLI does not look one up by name and knows nothing about the personal workspace: the Spotultra MCP works out whether a workspace is the personal one. The client agent obtains a GUID with the MCP's servers that find things by name.
