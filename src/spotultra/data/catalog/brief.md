# Build brief

## Objective

Deliver the semantic model and interactive report that satisfy the business requirement below, as a prototype for the user to review: follow the prototype workflow and stop where the guide says to stop for review.

## Inputs, read in place and never modified

- Requirement: `{requirement_path}/extracted/` (its items; `raw/` holds the documents they cite)
- Source documentation: {source_paths} (each `extracted/`; `raw/` holds the documents)
- Connection profile, the schema and values as the connection sees them: {profile_paths}
- Project folder, already initialised with `spotultra.yaml`: `{project_folder}`

Read nothing else outside the project folder except through the SpotUltra CLI. If the CLI does not give you something you need, stop and say so in your hand-back.

## How

Use the SpotUltra CLI (`{spotultra}`) for all Power BI work; run every command from the project folder. Start with `spotultra guide -p {project_folder}` and follow it. Bind models to the existing shared connections; never create connections or enter credentials. Do not set a refresh schedule. Pass `--replace` where the CLI asks for it.

## Done

The model and report are authored, deployed to the workspace in `spotultra.yaml` with the report bound to the model, the model has refreshed, and `spotultra ship` has verified them. Then hand back: the report URL, the workspace, model and report ids, what was built, the decisions you made, and any friction with the CLI. Do no bookkeeping beyond what `spotultra ship` writes.
