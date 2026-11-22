# SpotUltra

Build Power BI semantic models and interactive reports from a business requirement and the source system's documentation, for any data source. Power BI does the data work and the validation; the client agent reads one profile and writes small YAML specs; SpotUltra builds them locally, has them deployed, refreshed and verified through the Spotultra MCP, and hands back a link to review.

SpotUltra and the Spotultra MCP are one product, and the client agent runs both. SpotUltra does local development: it never signs in, reaches the network or looks anything up in the tenant. When a command needs the tenant it returns an instruction (`needs_mcp`) naming the steps to call on the MCP's `spotultra/cli` server and the command to run next; the MCP saves the tenant's answers as files in its data folder, and the command, run again with `--run-id`, reads them there. [docs/internals/tenant-work.md](docs/internals/tenant-work.md) explains the mechanism.

Everything SpotUltra is given and everything it builds lives in a catalog: the `catalog` folder of the Spotultra MCP's data folder (`spotultra-data/catalog`). The first delivery is a prototype for the user and their stakeholders to review; hardening follows once the design is agreed.

`spotultra` prints what SpotUltra can do, one line per category, and `spotultra capabilities <category>` opens one, a level at a time. For example report images, the client agent starts with `spotultra example --steps` and follows that workflow. For a Power BI model or report build, the agent starts with `spotultra catalog`.

SpotUltra requires the Spotultra MCP and is installed with it, through the optional `setup/cli` section of the MCP's setup, which the client agent follows: a virtual environment named `.venv` in this folder with the package installed in it, the MCP's `setup --data-home <data folder>` run again so the `catalog` folder exists, `~/.spotultra/settings.yaml` written with the data folder's location, and the catalog's scaffolding written:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/spotultra catalog init
```

```yaml
# ~/.spotultra/settings.yaml
mcp:
  data_root: <the Spotultra MCP's data folder, data.data_root in its status>
```

The tenant is the Spotultra MCP's saved tenant, which the MCP writes to `spotultra-data/tenant.json`; sign-in is the MCP's.

`spotultra catalog` reports local state and the next build step; the client agent follows it. The catalog's `_settings/` holds every default the user may change (naming convention, report templates), written from `src/spotultra/data/settings/` at `catalog init` and read from the catalog alone. The authoring guide, the source connector templates, the help text and the instruction texts ship inside the package at `src/spotultra/data/` (see its README); `SPOTULTRA_DATA_ROOT` points the CLI at another copy during development.

Documentation starts at [docs/README.md](docs/README.md): what SpotUltra is and where it is going, the catalog, the internals, and the command and configuration reference.
