# The workflow

`spotultra catalog` is a read-only report of where everything stands and the one next step. The orchestrating agent runs it, acts on `next`, and runs it again. The ladder is data, `src/spotultra/data/catalog/next.yaml`, and is decided per requirement in catalog order:

| State | Next step |
|---|---|
| no catalog | ask the user where it should go; `catalog init --chosen-by-user <location>` |
| not signed in | `auth login` |
| no requirement | `requirement new`, then `requirement add` |
| a requirement with no raw items | `requirement add --file` or `--text` |
| raw items but no checked overview name | extract the requirement into `extracted/`, overview first; `requirement check` |
| sources items name no data source | ask the user the source's name and kind; `data-source new`; link it; `connection add` |
| a named data source with no stored connection | ask which tenant connections reach it; `connection add` |
| a data source with no profiled connection | ask which connection the model reads from and which workspace; `connection discover` |
| a data source without documents | ask the user for the source documentation; `data-source add`; extract it; `data-source check` |
| a documented requirement without a model project | ask the workspace and the connection; `init --requirement` |
| a model project without shipped evidence | hand the Brief to a fresh build subagent |
| a built model project without a report project | `init --requirement ... --model` |
| a report project without shipped evidence | hand the report Brief to a fresh build subagent |
| every project built | give the user the URL, ids and decisions; wait for review |

Where a step needs the user's decision (the catalog's location, a source's name, the workspace, the connection), the text tells the agent to ask and never to choose.

## The Brief

When a project has no shipped evidence, `catalog` prints the Brief: the whole instruction for a fresh build subagent, from `src/spotultra/data/catalog/brief.md` for a model project and `brief-report.md` for a report project. It names the inputs the builder may read (the requirement's and the sources' `extracted/` folders, the connection profile, the project folder), the CLI, and what done means. The builder starts with `spotultra guide -p <project>` and follows it. Its context holds nothing else.

## Inside a build

The authoring guide (`spotultra guide`) is the builder's instruction. For a model project: `discover` writes the profile and a draft `model.yaml`; the builder renames, labels and adds measures per the requirement; `ship --until model` checks offline, deploys, binds to an existing connection, refreshes and evaluates every measure, then prints the command that creates the report project. For a report project: `dictionary` reads the deployed model, the builder writes `report.yaml` (what each page holds: slicers, figures, visuals, views; the template places and sizes them), `check` resolves every field against the deployed model, and `ship` deploys the report bound to it and verifies every visual.

## Prototype, then production

A prototype confirms the deploy, the refresh and the visuals, then stops for the user's review in the Power BI service. No figures are confirmed against the documentation, nothing is reconciled, no schedule is set, and the hand-back carries no numbers. `spotultra workflow production` on the model project, once the design is agreed, prints the hardening steps: write `checks.yaml` from the documented control totals, one row count per table and the requirement's decisions; ship until every check passes; set the refresh schedule the requirement names.
