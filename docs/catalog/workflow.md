# The workflow

`spotultra catalog` is a read-only report of where everything stands and the one next step. The orchestrating agent runs it, acts on `next`, and runs it again. The ladder is data, `src/spotultra/data/catalog/next.yaml`, and is decided per requirement in catalog order:

| State | Next step |
|---|---|
| the catalog folder has no scaffold | `catalog init` |
| no requirement | `requirement new --name`, then `requirement add` |
| a requirement with no raw items | `requirement add --file` or `--text` |
| the requirement links no data source | take the source's name and kind from the requirement or its documentation (ask the user only when they do not say); `data-source new`; `requirement set --data-source` |
| a named data source with no stored connection | list the tenant's connections with `spotultra connections --tenant`; record those whose path is the source's location, the ShareableCloud one when several reach it (ask the user only when unclear); `connection add` |
| a data source with no profiled connection | the connection and the workspace the user named (ask only for what they have not said); `connection discover` |
| a data source without documents | ask the user for the source documentation; `data-source add` |
| a documented requirement without a model project | the workspace, connection and folder already given (ask, in one question, only for what is missing); `init --requirement` |
| a model project without shipped evidence | hand the Brief to a fresh build subagent |
| a built model project without a report project | develop it where the user said the work goes (ask only when they have not); `init --requirement ... --model <dataset GUID>` |
| a report project without shipped evidence | hand the report Brief to a fresh build subagent |
| every project built | give the user the URL, ids and decisions; wait for review |

Where a step needs the user's decision (the workspace, the connection, where a project is developed), the text tells the agent to use what the user has already said and to ask, in one question, only for what they have not; it never chooses for them. A data source's name and kind come from the requirement or its documentation; the user is asked only when they do not say. A command that needs the tenant returns `needs_mcp`: the agent does its steps with the Spotultra MCP and runs its `then` command; `needs_user` asks for the human's authorization of the project's changes in its workspace ([tenant work](../internals/tenant-work.md)).

## The Brief

When a project has no shipped evidence, `catalog` prints the Brief: the whole instruction for a fresh build subagent, from `src/spotultra/data/catalog/brief.md` for a model project and `brief-report.md` for a report project. It names the inputs the builder may read (the requirement's and the sources' `raw/` folders, the connection profile, the project folder), the CLI, and what done means. The builder starts with `spotultra guide -p <project>` and follows it. Its context holds nothing else.

## Inside a build

The authoring guide (`spotultra guide`) is the builder's instruction. For a model project: `discover` writes the profile and a draft `model.yaml`; the builder renames, labels and adds measures per the requirement; `ship --until model` checks offline, deploys, binds each data source to its connection, refreshes and evaluates every measure, then prints the command that creates the report project; each step in the tenant is done by the Spotultra MCP from the instruction the command returns, and the command carries on when it is run again. For a report project: `dictionary` reads the deployed model, the builder writes `report.yaml` (what each page holds: slicers, figures, visuals, views; the template places and sizes them), `check` resolves every field against the deployed model, and `ship` deploys the report bound to it and verifies every visual.

## Prototype, then production

A prototype confirms the deploy, the refresh and the visuals, then stops for the user's review in the Power BI service. No figures are confirmed against the documentation, nothing is reconciled, no schedule is set, and the hand-back carries no numbers. `spotultra workflow production` on the model project, once the design is agreed, prints the hardening steps: write `checks.yaml` from the documented control totals, one row count per table and the requirement's decisions; ship until every check passes; set the refresh schedule the requirement names.
