# Configuration

Settings ship in `src/spotultra/data/config/settings.yaml`. Three layers override them, lowest to highest:

1. `SPOTULTRA_DATA_ROOT`: another `data/` folder (guide, help text, source templates, the shipped catalog settings and `config/settings.yaml`).
2. `SPOTULTRA_CONFIG`: a YAML file whose sections are merged over the shipped settings, key by key.
3. `SPOTULTRA_<SECTION>_<KEY>`: one setting from the environment, for example `SPOTULTRA_CLOUD_FABRIC_API`.

| Setting | Default | Purpose |
|---|---|---|
| `cloud.azure_name` | `AzureCloud` | Azure CLI cloud selected for service operations |
| `cloud.fabric_api` | `https://api.fabric.microsoft.com/v1` | Fabric REST base |
| `cloud.powerbi_api` | `https://api.powerbi.com/v1.0/myorg` | Power BI REST base |
| `cloud.powerbi_portal` | `https://app.powerbi.com` | links in command output |
| `cloud.powerbi_xmla` | `powerbi://api.powerbi.com/v1.0/myorg` | XMLA endpoint |
| `resources.powerbi`, `resources.fabric` | the public cloud audiences | token audiences |
| `auth.home` | `~/.spotultra` | remembered catalog locations |
| `auth.azure_home` | `~/.azure` | Azure CLI's public account metadata directory; `AZURE_CONFIG_DIR` takes precedence |
| `auth.azure_profile` | `azureProfile.json` | public account metadata file used by offline status |
| `auth.azure_cli` | `az` | Azure CLI executable |
| `auth.device_code` | `true` | browser-free device-code flow when cached sign-in cannot be reused |
| `http.max_retries` | 4 | retries on `http.retry_status` (429, 500, 502, 503, 504) |
| `http.backoff_seconds` | 2 | base delay between retries |
| `http.poll_seconds` | 1 | first poll of a long-running operation; grows by half each time up to the service's `Retry-After` |
| `connections.paths` | ADLS, Blob, SQL | fallback path formats for source types whose template declares no `connection:` |
| `connections.ignore` | `,1433` | fragments dropped before matching a path |

The report theme, visual vocabulary, authoring rules and naming convention are not package settings: they live in the catalog's `_settings/`, written from the package at `catalog init` and read from the catalog alone.

The selected catalog's `scaffold.json.tenant_id` is the authoritative tenant setting. Commands scope `tenant.id` from that field ahead of package and environment settings. `spotultra auth tenant <tenant-id>` stores a canonical tenant GUID there; without an argument it reports the selected tenant and cached identity. Switching tenants retains existing sign-ins and keeps preview destinations, item ownership and model hashes separate for each tenant.

`auth status` and the catalog report inspect Azure CLI's public account metadata without network access or token acquisition. SpotUltra does not read its token cache for status. A cached identity does not confirm that tokens are currently usable or that service permissions are present.

Two environment variables are not settings keys: `SPOTULTRA_WORKSPACE` overrides `workspace` in `spotultra.yaml`, and `SPOTULTRA_CATALOG` names the SpotUltra catalog (the `spotultra-catalog` directory holding `scaffold.json`) ahead of the walk up from the current directory (a `scaffold.json` in each directory or in a `spotultra-catalog` beside it) and the catalogs `catalog init` remembered under `auth.home/catalog.json`, newest first.

## Sign-in and local processing

Cloud operations use the installed Azure CLI and Microsoft's built-in sign-in. SpotUltra requires no SpotUltra-owned or customer-managed application registration, client ID or client secret. Azure CLI manages the authentication session; SpotUltra requests tokens for the catalog's tenant and the configured Power BI or Fabric audience.

The client agent runs `spotultra auth login --device-code` to reuse suitable cached credentials or start a device-code sign-in without opening a browser. The user completes any Microsoft sign-in or MFA challenge. An Azure subscription is not required for Power BI-only work; sign-in allows an account with no Azure subscriptions. The user's Power BI/Fabric access and licensing still govern service operations.

Catalog creation and image processing are local and require no Microsoft sign-in or Azure CLI installation. `catalog init --tenant <tenant-id>` can record an explicit tenant. Without it, initialization uses a scoped tenant or Azure CLI's cached default when available; otherwise the catalog starts with a null tenant. The client agent can process images locally and select a tenant with `auth tenant` before sign-in or publication.

## Data source connections

SpotUltra never sends credentials and never creates connections. After deploying a model it reads the model's data sources from Power BI, matches each to an existing shared connection by type and path, and binds them. A source with no matching connection stops the deploy before any refresh. A source template declares how its models bind (`connection: {type, path}` in `data/library/sources/<name>.yaml`); `connections.paths` is used only for source types no template declares.

The workspace `init`, `connection probe` and `connection discover` deploy to defaults to the user's My Workspace, resolved through the Fabric workspace list as the workspace of type Personal; the CLI tells the agent to ask the user whether that or another workspace is wanted. Power BI REST calls drop the `/groups/<id>` segment for the personal workspace, and every portal URL SpotUltra hands back names the tenant (`?ctid=<tenant id>`), as in `https://app.powerbi.com/groups/me/list?ctid=<tenant id>`.
