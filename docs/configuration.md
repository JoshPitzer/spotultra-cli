# Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SPOTULTRA_DATA_ROOT` | the package's own `data/` folder | guide, source templates, theme, rules, roles |
| `SPOTULTRA_WORKSPACE` | `workspace` in `spotultra.yaml` | override target workspace |
| `SPOTULTRA_CLIENT_ID` | spotultra-fabric-pbi-app | Entra public client application |
| `SPOTULTRA_TENANT_ID` | registration tenant | authority tenant |
| `SPOTULTRA_AUTHORITY_HOST` | `https://login.microsoftonline.com` | sovereign clouds |
| `SPOTULTRA_HOME` | `~/.spotultra` | protected token cache and selected account |
| `SPOTULTRA_TOKEN_PROVIDER` | `msal` | `azcli` borrows an Azure CLI session (developer machines) |
| `SPOTULTRA_FABRIC_API` | `https://api.fabric.microsoft.com/v1` | Fabric REST base |
| `SPOTULTRA_POWERBI_API` | `https://api.powerbi.com/v1.0/myorg` | Power BI REST base |
| `SPOTULTRA_POWERBI_PORTAL` | `https://app.powerbi.com` | links in command output |

## Entra application

A public client registration with redirect `http://localhost` (Mobile and desktop) and delegated permissions:

- Power BI Service: `Dataset.ReadWrite.All`, `Report.ReadWrite.All`, `Workspace.Read.All`
- Microsoft Fabric: `Item.ReadWrite.All`, `Workspace.Read.All`, `Connection.Read.All`

## Data source connections

SpotUltra never sends credentials and never creates connections. After deploying a model it reads the model's data sources from Power BI, matches each to an existing shared connection by type and path, and binds them. A source with no matching connection stops the deploy before any refresh. Supporting a new source type means adding its path format under `connections.paths`.
