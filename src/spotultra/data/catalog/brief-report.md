# Build brief: interactive report

## Objective

Deliver the interactive report that satisfies the business requirement below on its deployed semantic model, as a prototype for the user to review: follow the prototype workflow and stop where the guide says to stop for review. A prototype confirms that the report deploys bound to the model and that every visual verifies; it does not confirm figures or reconcile them. That is production work, after the review.

## Inputs, read in place and never modified

- Requirement: `{requirement_path}/extracted/` (its items; `raw/` holds the documents they cite)
- Source documentation: {source_paths} (each `extracted/`; `raw/` holds the documents)
- Semantic model: `{model}` in workspace `{workspace}`, already deployed and refreshed; `spotultra dictionary` reads its tables, columns, measures and relationships into dictionary.md, the fields the report may use
- Project folder, already initialised with `spotultra.yaml`: `{project_folder}`

Read nothing else outside the project folder except through the SpotUltra CLI. If the CLI does not give you something you need, stop and say so in your hand-back.

## How

Use the SpotUltra CLI (`{spotultra}`) for all Power BI work; run every command from the project folder. The CLI does not reach the tenant itself: when a command returns `needs_mcp`, do the steps it lists with the Spotultra MCP exactly as it says, then run its `then` command. The user has authorized this project's changes in its workspace: when a command returns `needs_user` for this project and the workspace in `spotultra.yaml`, run its `then` command, which adds `--authorized-by-user`; pass that option for nothing else. Never pass `--approved-by-user`: when a command needs the user's approval to change an item this project did not author, stop and hand that back. Start with `spotultra guide -p {project_folder}` and follow it: `spotultra dictionary`, write `report.yaml`, `spotultra check`, `spotultra ship`. Nothing here builds, deploys or refreshes the model; a field the report needs and the model lacks is a finding for the hand-back, not a change to make here. Never create connections or enter credentials.

## Done

The report is deployed to the workspace in `spotultra.yaml`, bound to the model, and `spotultra ship` has verified every visual. Then hand back: the report URL, the workspace, model and report ids, what was built, the decisions you made, and any friction with the CLI. The user reviews the report in the Power BI service, so the hand-back carries no figures. Do no bookkeeping beyond what `spotultra ship` writes.
