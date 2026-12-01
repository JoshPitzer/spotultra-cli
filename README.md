# SpotUltra CLI

SpotUltra CLI provides local development capabilities for your AI assistant. It uses SpotUltra MCP when Microsoft connectivity is needed.

The command is `spotultra`. Current capabilities include semantic model and interactive report development, source profiling, and local project catalogs.

## Requirements

- Python 3.10 or later.
- A client agent that can run shell commands and use SpotUltra MCP.
- SpotUltra MCP configured on the same machine for deployment and other tenant operations.

## Get started

Go to [Try SpotUltra](https://www.spotultra.com/try-now/), copy the setup request, and paste it into Codex or Claude Code.

Your AI assistant checks prerequisites, installs and configures SpotUltra MCP and CLI, guides you through your account and data-folder choices and Microsoft sign-in, and verifies the connection. You provide approvals and complete browser sign-in while the assistant performs setup.

The assistant configures the CLI to use the selected MCP data folder and initializes its catalog. The package includes the CLI's guides, help, templates, rules and defaults.

## Working with SpotUltra

Describe the development work you need in your assistant chat. Your assistant uses the available CLI capabilities for that work and connects through MCP when Microsoft operations are needed. Tenant operations use your Microsoft permissions and require your authorization for the requested work. The CLI has no separate Microsoft sign-in.

## Updates and removal

Ask your assistant to update or remove the installed packages. Use [Try SpotUltra](https://www.spotultra.com/try-now/) as the entry point for current setup instructions. The user catalog, templates and MCP data live outside the installed packages; tell your assistant whether to retain them.

## Development

See [Contributing](https://github.com/JoshPitzer/spotultra-cli/blob/main/CONTRIBUTING.md) for developer setup, tests, corpus resource ownership and package builds. The [documentation index](https://github.com/JoshPitzer/spotultra-cli/blob/main/docs/README.md) covers the catalog, commands, configuration and internals. Release changes are recorded in the [changelog](https://github.com/JoshPitzer/spotultra-cli/blob/main/CHANGELOG.md).

## License

Copyright 2026 Joshua Pitzer. Licensed under the [Apache License, Version 2.0](https://www.apache.org/licenses/LICENSE-2.0). The package includes `LICENSE` and `NOTICE`; third-party dependencies retain their own licenses.
