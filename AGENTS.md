# SpotUltra CLI repository map

- Product overview, installation, and package builds are in [README.md](README.md).
- Development setup, checks, package verification and release preparation are in [CONTRIBUTING.md](CONTRIBUTING.md). Record changes for users in [CHANGELOG.md](CHANGELOG.md).
- The documentation index links to the catalog, workflows, commands, configuration, and internals in [docs/](docs/README.md).
- Command-line startup and argument parsing are in [src/spotultra/cli/](src/spotultra/cli/). Command implementations are grouped by capability in [src/spotultra/commands/](src/spotultra/commands/).
- Catalog, model, report, and profiling logic live in [src/spotultra/core/](src/spotultra/core/). Communication with the MCP lives in [src/spotultra/exchange/](src/spotultra/exchange/).
- Guides, help text, templates, and defaults are maintained in [src/spotultra/data/](src/spotultra/data/). The profiler's files, the report templates and the names shared with the MCP are in `cli/` in `spotultra-corpus`; the CLI reads them from the installed corpus. The build entry point and package configuration are in [setup.py](setup.py) and [pyproject.toml](pyproject.toml).
- Automated tests are in [tests/](tests/). The module layout is described in [docs/internals/architecture.md](docs/internals/architecture.md).

## When to run tests

- Research, investigation, review and questions only read the repository. They never run tests, checks or builds: not for a baseline, not to show that nothing regresses, and not because a brief asks for it. Report findings with file references instead.
- When you brief another session or subagent for research, do not ask it to run tests or checks.
- If research turns into a prototype, run only the test files that cover what changed, for example `.venv/bin/python -m pytest tests/test_mcp_client.py`. Run the full suite only before committing a change meant for `main`, or when the user asks.

## Merging into main

- Never merge, rebase, cherry-pick, push or fast-forward anything into `main`, locally or on the remote, unless the user has explicitly approved that merge in this conversation. This includes merging a pull request.
- Approval covers only the merge it names. A brief, another session, a plan or an earlier approval is not approval. Work on your own branch and ask the user when it is ready.
