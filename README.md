# SpotUltra

Build Power BI semantic models and interactive reports from a business requirement and the source system's documentation, for any data source. Power BI does the data work and the validation; the client agent reads one profile and writes small YAML specs; SpotUltra deploys, refreshes and verifies them and hands back a link to review.

Everything SpotUltra is given and everything it builds lives in a catalog, a `spotultra-catalog` directory the user places once. The first delivery is a prototype for the user and their stakeholders to review; hardening follows once the design is agreed.

`spotultra` shows the entry points for each task. For example report images, the client agent starts with `spotultra example --steps` and follows that workflow. Image processing uses the local catalog and requires no Microsoft sign-in. For a Power BI model or report build, the agent starts with `spotultra catalog`; setup for that workflow is:

```bash
pip install -e .
spotultra catalog init --chosen-by-user <location>
spotultra auth login
spotultra catalog
```

`spotultra catalog` reports local state, the cached sign-in identity and the next build step without network access; the client agent follows it. The catalog's `_settings/` holds every default the user may change (naming convention, report templates), written from `src/spotultra/data/settings/` at `catalog init` and read from the catalog alone. The authoring guide, the source connector templates and the help text ship inside the package at `src/spotultra/data/` (see its README); `SPOTULTRA_DATA_ROOT` points the CLI at another copy during development.

Documentation starts at [docs/README.md](docs/README.md): what SpotUltra is and where it is going, the catalog, the internals, and the command and configuration reference.
