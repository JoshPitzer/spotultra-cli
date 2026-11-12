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

Use the SpotUltra CLI (`{spotultra}`) for all Power BI work; run every command from the project folder. Start with `spotultra guide -p {project_folder}` and follow it: `spotultra dictionary`, write `report.yaml`, `spotultra check`, `spotultra ship`. Nothing here builds, deploys or refreshes the model; a field the report needs and the model lacks is a finding for the hand-back, not a change to make here. Never create connections or enter credentials. Use `--replace` only if the user has authorized overwriting that specific item. Otherwise stop at the collision and report its workspace, name and ID so the user can choose whether to overwrite it or use a different project name.

## Done

The report is deployed to the workspace in `spotultra.yaml`, bound to the model, and `spotultra ship` has verified every visual. Then hand back: the report URL, the workspace, model and report ids, what was built, the decisions you made, and any friction with the CLI. The user reviews the report in the Power BI service, so the hand-back carries no figures. Do no bookkeeping beyond what `spotultra ship` writes.
