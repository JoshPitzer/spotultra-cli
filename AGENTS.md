# SpotUltra CLI repository map

- Product overview, installation, and package builds are in [README.md](README.md).
- Development setup, checks, package verification and release preparation are in [CONTRIBUTING.md](CONTRIBUTING.md). Record changes for users in [CHANGELOG.md](CHANGELOG.md).
- The documentation index links to the catalog, workflows, commands, configuration, and internals in [docs/](docs/README.md).
- Command-line startup and argument parsing are in [src/spotultra/cli/](src/spotultra/cli/). Command implementations are grouped by capability in [src/spotultra/commands/](src/spotultra/commands/).
- Catalog, model, report, and profiling logic live in [src/spotultra/core/](src/spotultra/core/). Communication with the MCP lives in [src/spotultra/exchange/](src/spotultra/exchange/). Source adapters live in [src/spotultra_source_adapters/](src/spotultra_source_adapters/).
- Guides, help text, templates, and defaults are maintained in `cli/` in the sibling `spotultra-corpus` checkout. The build stages them in `src/spotultra/data/`. The build entry point and package configuration are in [setup.py](setup.py) and [pyproject.toml](pyproject.toml).
- Automated tests are in [tests/](tests/). The module layout is described in [docs/internals/architecture.md](docs/internals/architecture.md).
