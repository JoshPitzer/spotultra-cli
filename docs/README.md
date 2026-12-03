# SpotUltra documentation

For development setup, checks and release preparation, read [Contributing](../CONTRIBUTING.md). The [changelog](../CHANGELOG.md) records changes to install, use and upgrade the CLI.

Read in this order; each page goes one level deeper than the one before.

1. [The catalog](catalog/README.md): the one place on the user's machine that SpotUltra maintains. Its layout and principles, then one page per concern:
   - [Requirements](catalog/requirements.md): what the business asked for, as received.
   - [Data sources and connections](catalog/data-sources.md): what a requirement draws on, and how SpotUltra reaches and profiles it.
   - [Projects](catalog/projects.md): semantic model projects and interactive report projects, their names and their records.
   - [Settings](catalog/settings.md): the defaults the user may change, and how they get into a catalog.
   - [The workflow](catalog/workflow.md): how an agent takes a requirement to a reviewed prototype, step by step.
2. Internals, for changing SpotUltra itself:
   - [Architecture](internals/architecture.md): modules, the import rules the tests enforce, and what is extended by data.
   - [Discovery](internals/discovery.md): how a source is probed and profiled.
   - [Verification](internals/verification.md): what `check`, `ship` and `verify` prove before and after deployment.
   - [Tenant work](internals/tenant-work.md): how a command has the Spotultra MCP do its work in the tenant and reads the answers.
3. Reference:
   - [Commands](reference/commands.md): every command, what it does and what it refuses.
   - [Configuration](reference/configuration.md): package settings, the installed settings file, environment variables and the Spotultra MCP's data folder.
   - [MCP discovery](reference/mcp-discovery.md): the installation metadata `spotultra mcp-discovery` gives the Spotultra MCP to register the CLI.

The authoring guide the build agent reads is data, not documentation: `src/spotultra/data/GUIDE.md`, printed by `spotultra guide`. The catalog's own README is written from `src/spotultra/data/scaffold/catalog.md` at `catalog init`.

[Release preparation](releasing.md) describes public beta identities, source/corpus coordination, review-before-publication controls and registry setup.
