# Build brief

## Objective

Deliver the semantic model and the interactive report that satisfy the business requirement below, as a prototype for the user to review: follow the prototype workflow and stop where the guide says to stop for review. A prototype confirms that the model deploys and refreshes and that the report deploys and verifies; it does not confirm figures against the documentation or reconcile them. That is production work, after the review.

They are two projects. The semantic model is built in the project folder below. The interactive report is a project of its own, bound to the deployed model: once the model ship has completed, `spotultra init --requirement <id> --model <dataset GUID> --workspace <workspace GUID>` with `--in-catalog` or `--directory <folder>` (the ship's `next` line gives the exact command) creates it, with its folder under `projects/interactive-reports/`, and the report is written and shipped from that folder. Never put report.yaml in the model project.

## Inputs, read in place and never modified

- Requirement: `{requirement_path}/extracted/` (its items; `raw/` holds the documents they cite)
- Source documentation: {source_paths} (each `extracted/`; `raw/` holds the documents)
- Connection profile, the schema and values as the connection sees them: {profile_paths}
- Project folder, already initialised with `spotultra.yaml`: `{project_folder}`

Read nothing else outside the project folder except through the SpotUltra CLI. If the CLI does not give you something you need, stop and say so in your hand-back.

## How

Use the SpotUltra CLI (`{spotultra}`) for all Power BI work; run every command from the project folder. The CLI does not reach the tenant itself: when a command returns `needs_mcp`, do the steps it lists with the Spotultra MCP exactly as it says, then run its `then` command. The user has authorized this project's changes in its workspace: when a command returns `needs_user` for this project and the workspace in `spotultra.yaml`, run its `then` command, which adds `--authorized-by-user`; pass that option for nothing else. Never pass `--approved-by-user`: when a command needs the user's approval to change an item this project did not author, stop and hand that back. Start with `spotultra guide -p {project_folder}` and follow it. Bind models to the connections the catalog records; when none reaches a source, hand that back for a connection to be created through the Spotultra MCP under the human's authorization. Never enter credentials. Do not set a refresh schedule.

## Done

The model is deployed to the workspace in `spotultra.yaml` and has refreshed; the report project exists and its report is deployed bound to that model; `spotultra ship` has verified both. Then hand back: the report URL, the workspace, model and report ids, what was built, the decisions you made, and any friction with the CLI. The user reviews the report in the Power BI service, so the hand-back carries no figures. Do no bookkeeping beyond what `spotultra ship` writes.
