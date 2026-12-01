# SpotUltra CLI Privacy Policy

Last updated: December 1, 2026

This Privacy Policy explains how information is handled when you use SpotUltra CLI, including local development files, connected-service operations and information made available to your AI agent.

SpotUltra CLI does not send your project data, source data or results to the project maintainer. The maintainer does not collect, host or manage the data processed through your installation.

## Information processed and its purposes

The CLI processes information needed for the development and operations you request. Depending on your workflow, this includes:

- Settings, requirements, source descriptions, connection details and resource identifiers.
- Project specifications, model and report definitions, queries and generated files.
- Source inventories and profiles, statistics, sample values and query results.
- Documents, images, logos, templates and other assets you make available.
- Command arguments, progress, errors, retry records and staged deployment files.

This information supports local development, source discovery and profiling, validation, deployment and recovery of interrupted work. Profiles and diagnostic output can include actual business or personal data, as well as metadata.

## Local files

Settings, catalogs, templates, project files, downloads and command records are stored in your configured folders. These are ordinary files under your filesystem's access controls. Synchronization, backups, shared folders and version control can retain additional copies.

The CLI uses the configured MCP data folder and can also use project directories you select. Avoid including credentials in command arguments or project files: arguments can be recorded, and file contents can become part of generated outputs or deployments.

## Connected services and cloud processing

The CLI communicates with your running SpotUltra MCP to perform Microsoft operations. Requests can contain queries, identifiers, parameters and references to staged files. The CLI has no separate Microsoft sign-in. Microsoft authentication and MCP storage are described in the [SpotUltra MCP Privacy Policy](https://github.com/JoshPitzer/spotultra-mcp/blob/main/PRIVACY.md).

Deployment sends the relevant definitions and assets to Microsoft. Discovery, refresh and profiling can access connected databases, files and APIs through your configured Microsoft permissions, connections and gateways. Profiling can deploy and execute notebooks or pipelines in Fabric and store profiles, source values, results and diagnostic information in OneLake. Some results are also saved locally.

Microsoft, connected source providers and any network infrastructure you configure process information under their applicable policies and your organization's arrangements. Their processing is separate from the project maintainer.

## AI agents and their providers

Your AI agent and its provider may receive and retain prompts, conversation history, tool requests and results, resource information, query output, file contents, images and diagnostics made available during your work. What is shared depends on the agent's permissions, the features you use, your account settings and your organization's agreement. Running SpotUltra locally does not determine where your AI provider processes or stores that information.

Review the terms, privacy policy, data-use and training settings, and retention controls that apply to your chosen AI product. Provider references include [OpenAI's terms and privacy policies](https://openai.com/policies/) and [Anthropic's terms and privacy policies](https://www.anthropic.com/legal).

For enterprise requirements, evaluate **Zero Data Retention (ZDR)** or equivalent enterprise retention controls with your AI provider. Confirm eligibility and coverage for the specific agent, account, authentication method and features your organization uses. An arrangement for an underlying API does not automatically cover every agent product. See [OpenAI's API data controls](https://developers.openai.com/api/docs/guides/your-data) and [Claude Code's ZDR documentation](https://code.claude.com/docs/en/zero-data-retention).

Your AI provider controls its retention arrangements. SpotUltra does not enable or guarantee ZDR, and provider ZDR does not erase your local files or data retained by Microsoft or other services.

## Retention and your choices

The CLI has no general automatic expiry for local settings, projects, profiles, command records or saved results. Individual commands can replace outputs or clear working files, but completion of a command does not erase all related information.

Uninstalling the package leaves separately stored settings, catalogs, templates and project data in place. Review and remove files you no longer need, including synchronized or backed-up copies. Project-removal commands may leave files held in external project directories.

Cloud profiling resources and stored profiles can remain available after a run. Deleting local files does not remove deployed Microsoft items, cloud profiles, source-system logs or AI-provider records. Manage those resources and their retention through the relevant service and organizational controls.

## Repository activity

Information you choose to publish in GitHub issues, pull requests or other public contributions is visible to others. Do not include credentials or private customer data. GitHub handles repository activity under its [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
