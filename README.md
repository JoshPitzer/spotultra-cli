# SpotUltra CLI

SpotUltra builds Power BI semantic models and interactive reports from a business requirement and the source system's documentation. A client agent runs the CLI, prepares the project specifications, and uses its results to carry the work through to a report the user can review.

The command is `spotultra`. It builds files locally and delegates Microsoft authentication and tenant operations to a running SpotUltra MCP on the same machine.

## Requirements

- Python 3.10 or later.
- A client agent that can run shell commands and use SpotUltra MCP.
- SpotUltra MCP configured on the same machine for deployment and other tenant operations.

## Get started

Go to [Try SpotUltra](https://www.spotultra.com/try-now/), copy the setup request, and paste it into Codex or Claude Code.

Your AI assistant checks prerequisites, installs and configures SpotUltra MCP and CLI, guides you through your account and data-folder choices and Microsoft sign-in, and verifies the connection. You provide approvals and complete browser sign-in while the assistant performs setup.

The assistant configures the CLI to use the selected MCP data folder and initializes its catalog. The package includes the CLI's guides, help, templates, rules and defaults.

## Working with SpotUltra

Describe the semantic model or interactive report you need in your MCP-enabled assistant chat. Your assistant uses the CLI for local authoring and validation, and MCP for Microsoft connectivity. Tenant operations use your Microsoft permissions and require your authorization for the requested work. The CLI has no separate Microsoft sign-in.

## Updates and removal

Ask your assistant to update or remove the installed packages. Use [Try SpotUltra](https://www.spotultra.com/try-now/) as the entry point for current setup instructions. The user catalog, templates and MCP data live outside the installed packages; tell your assistant whether to retain them.

## Development

See [Contributing](https://github.com/JoshPitzer/spotultra-cli/blob/main/CONTRIBUTING.md) for developer setup, tests, corpus resource ownership and package builds. The [documentation index](https://github.com/JoshPitzer/spotultra-cli/blob/main/docs/README.md) covers the catalog, commands, configuration and internals. Release changes are recorded in the [changelog](https://github.com/JoshPitzer/spotultra-cli/blob/main/CHANGELOG.md).

## License

Copyright 2026 Joshua Pitzer. Distributed under the PolyForm Shield License 1.0.0. The complete license and required notice are included in the package's `LICENSE` file.
