# Projects

A project is one deliverable: a semantic model, or one interactive report on a deployed model. They are never bundled: a model project refuses `report.yaml`, and each report binds to the deployed model from its own project.

## Layout

```
projects/
  semantic-models/<project-id>/
    spotultra.yaml       name, workspace, source (template and params), requirement, data_sources, connection, workflow, report_template
    model.yaml           the semantic model
    checks.yaml          reconciliation checks (production workflow)
    profile.md           the source profile discover wrote or reused
    .spotultra/          state, run log, evidence and remediation written by ship
  interactive-reports/<project-id>/
    spotultra.yaml       name, workspace, model (the deployed model's name), model_project, requirement, workflow, report_template
    report.yaml          the interactive report
    dictionary.md        the deployed model as the report may use it
    .spotultra/          state, run log, evidence and remediation written by ship
```

## Creating a project

`init --requirement <id> --template <t> --param K=V --workspace <ws>` creates a model project inside the catalog, named from the requirement's overview `name`, records the requirement and the data sources its sources items name, and registers the project in the requirement's `projects.json`. `spotultra catalog` proposes the exact command once the requirement is documented and its connection profiled.

`init --requirement <id> --model "<deployed model name>" --workspace <ws>` creates a report project the same way, bound to the named deployed model, with `model_project` naming the model project that deploys it. The model project's `ship` prints this command when the model is ready, and `spotultra catalog` proposes it when a built model project has no report project.

## The report template

`report_template` in `spotultra.yaml` names the template the project builds with, by id or name, written by `init --report-template <id|name>` after resolving the name; a project that names none builds with the catalog's default. A model project reads the template's rules too (the companion suffix, the prior-year words, the draft's names), so a report and the model it binds to should name templates that agree on those; `report-template new` copies them from the source template.

## Names

Deployed items are named from the catalog's naming convention, `_settings/naming-conventions.yaml`, rendered over the project name: by default `{name} Semantic Model`, `{name} Report`, `{name} Discovery` and `{name} Probe`. `discover` writes the model name into the draft, a report project's report takes its name from the convention, `init` checks the workspace for those names, and `check` refuses a `model.yaml` or `report.yaml` whose name departs from it. See [settings](settings.md).

## Records

- `.spotultra/state.json` in each project records what it deployed: item ids, definition hashes, refresh ids, bound connections. `ship` uses it to skip an unchanged model or report and to refuse overwriting an item this project did not deploy (`--replace` overrides).
- `inventory.json` at the catalog root is the catalog-wide view: one entry per deployed item with its project, requirement, workspace and item ids, and deploy and refresh times. Every deploy and refresh passes through one function that keeps it; `remove-model` drops the entry with the item.
- `.spotultra/evidence/` holds the README, bindings, verify results and the run log table from the last ship; `remediation.json` lists every failure with its kind and detail.
- `.spotultra/runlog.jsonl` records every project command with its arguments, timing and outcome.

## Workflow

`workflow:` in `spotultra.yaml` is `prototype`, the default, or `production`. A prototype stops for review once the model has refreshed and the report has verified. `spotultra workflow production` on an agreed prototype starts hardening. See [the workflow](workflow.md).
