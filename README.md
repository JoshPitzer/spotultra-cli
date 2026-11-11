# SpotUltra

Build Power BI semantic models and interactive reports from a business requirement and the source system's documentation, for any data source. Power BI does the data work and the validation; the client agent reads one profile and writes small YAML specs; SpotUltra deploys, refreshes and verifies them and hands back a link to review.

Everything SpotUltra is given and everything it builds lives in a catalog, a `spotultra-catalog` directory the user places once. The first delivery is a prototype for the user and their stakeholders to review; hardening follows once the design is agreed.

`spotultra` prints what SpotUltra can do, one line per category, and `spotultra capabilities <category>` opens one, a level at a time. For example report images, the client agent starts with `spotultra example --steps` and follows that workflow. Catalog creation and image processing are local and require no Microsoft sign-in or Azure CLI installation. For a Power BI model or report build, the agent starts with `spotultra catalog`.

Cloud operations use the installed Azure CLI with Microsoft's built-in sign-in; no SpotUltra-owned or customer-managed app registration, client ID or client secret is required. An Azure subscription is not required for Power BI-only work. The client agent performs setup and hands the user any Microsoft sign-in or MFA prompt:

```bash
pip install -e .
spotultra catalog init --chosen-by-user <location> --tenant <tenant-id>
spotultra auth login --device-code
spotultra catalog
```

The catalog's `scaffold.json.tenant_id` selects the tenant. `spotultra auth tenant <tenant-id>` changes it through the CLI, retaining cached sign-ins and separate preview destinations for each tenant. When initializing without `--tenant`, the CLI uses an existing scoped or cached default tenant when available; otherwise the catalog remains available for local work until the agent selects a tenant.

`spotultra catalog` reports local state, the cached sign-in identity and the next build step without network access; the client agent follows it. The catalog's `_settings/` holds every default the user may change (naming convention, report templates), written from `src/spotultra/data/settings/` at `catalog init` and read from the catalog alone. The authoring guide, the source connector templates and the help text ship inside the package at `src/spotultra/data/` (see its README); `SPOTULTRA_DATA_ROOT` points the CLI at another copy during development.

Documentation starts at [docs/README.md](docs/README.md): what SpotUltra is and where it is going, the catalog, the internals, and the command and configuration reference.
