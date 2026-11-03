# SpotUltra

Build Power BI semantic models and interactive reports from four small YAML files, for any data source and any business requirement. Power BI does the data work and the validation; the client LLM reads one profile and writes specs.

```bash
pip install -e .
spotultra auth login
spotultra guide
```

The authoring guide, source templates, theme, rules and role instructions ship inside the package at `src/spotultra/data/` (see its README); `SPOTULTRA_DATA_ROOT` points the CLI at another copy during development.

- [Architecture](docs/architecture.md)
- [Configuration](docs/configuration.md)
- [Commands](docs/commands.md)
