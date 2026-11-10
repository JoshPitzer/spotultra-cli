# Configuration

Settings ship in `src/spotultra/data/config/settings.yaml`. Three layers override them, lowest to highest:

1. `SPOTULTRA_DATA_ROOT`: another `data/` folder (guide, help text, source templates, the shipped catalog settings and `config/settings.yaml`).
2. `SPOTULTRA_CONFIG`: a YAML file whose sections are merged over the shipped settings, key by key.
3. `SPOTULTRA_<SECTION>_<KEY>`: one setting from the environment, for example `SPOTULTRA_CLOUD_FABRIC_API`.

| Setting | Default | Purpose |
|---|---|---|
| `registration.client_id` | the shipped registration | Entra public client application |
| `registration.tenant_id` | registration tenant | authority tenant |
| `cloud.authority_host` | `https://login.microsoftonline.com` | sovereign clouds |
| `cloud.authority_aliases` | public authority host with its `login.windows.net` alias | authority host groups accepted when reading cached sign-in identity offline |
| `cloud.fabric_api` | `https://api.fabric.microsoft.com/v1` | Fabric REST base |
| `cloud.powerbi_api` | `https://api.powerbi.com/v1.0/myorg` | Power BI REST base |
| `cloud.powerbi_portal` | `https://app.powerbi.com` | links in command output |
| `cloud.powerbi_xmla` | `powerbi://api.powerbi.com/v1.0/myorg` | XMLA endpoint |
| `resources.powerbi`, `resources.fabric` | the public cloud audiences | token audiences |
| `auth.home` | `~/.spotultra` | protected token cache and selected account |
| `auth.provider` | `msal` | `azcli` borrows an Azure CLI session (developer machines) |
| `http.max_retries` | 4 | retries on `http.retry_status` (429, 500, 502, 503, 504) |
| `http.backoff_seconds` | 2 | base delay between retries |
| `http.poll_seconds` | 1 | first poll of a long-running operation; grows by half each time up to the service's `Retry-After` |
| `connections.paths` | ADLS, Blob, SQL | fallback path formats for source types whose template declares no `connection:` |
| `connections.ignore` | `,1433` | fragments dropped before matching a path |

The report theme, visual vocabulary, authoring rules and naming convention are not package settings: they live in the catalog's `_settings/`, written from the package at `catalog init` and read from the catalog alone.

`auth status` and the catalog report read existing local sign-in state without network discovery or token acquisition. Cached accounts must belong to the configured authority host or its configured alias group. When using another cloud, set its authority host and any aliases in `cloud.authority_aliases`; groups for other clouds are ignored. A cached identity does not confirm that tokens are currently usable or that service permissions are present.

Two environment variables are not settings keys: `SPOTULTRA_WORKSPACE` overrides `workspace` in `spotultra.yaml`, and `SPOTULTRA_CATALOG` names the SpotUltra catalog (the `spotultra-catalog` directory holding `scaffold.json`) ahead of the walk up from the current directory (a `scaffold.json` in each directory or in a `spotultra-catalog` beside it) and the catalogs `catalog init` remembered under `auth.home/catalog.json`, newest first.

## Entra application

A public client registration with redirect `http://localhost` (Mobile and desktop) and delegated permissions:

- Power BI Service: `Dataset.ReadWrite.All`, `Report.ReadWrite.All`, `Workspace.Read.All`
- Microsoft Fabric: `Item.ReadWrite.All`, `Workspace.Read.All`, `Connection.Read.All`

## Data source connections

SpotUltra never sends credentials and never creates connections. After deploying a model it reads the model's data sources from Power BI, matches each to an existing shared connection by type and path, and binds them. A source with no matching connection stops the deploy before any refresh. A source template declares how its models bind (`connection: {type, path}` in `data/library/sources/<name>.yaml`); `connections.paths` is used only for source types no template declares.

The workspace `init`, `connection probe` and `connection discover` deploy to defaults to the user's My Workspace, resolved through the Fabric workspace list as the workspace of type Personal; the CLI tells the agent to ask the user whether that or another workspace is wanted. Power BI REST calls drop the `/groups/<id>` segment for the personal workspace, and every portal URL SpotUltra hands back names the tenant (`?ctid=<tenant id>`), as in `https://app.powerbi.com/groups/me/list?ctid=<tenant id>`.
