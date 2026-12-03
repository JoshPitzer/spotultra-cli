# Projects

A project is one deliverable: a semantic model, or one interactive report on a deployed model. They are never bundled: a model project refuses `report.yaml`, and each report binds to the deployed model from its own project.

## Layout

```
projects/
  semantic-models/<project-id>/
    spotultra.yaml       project, name, workspace, source (template and params) or sources with connections, requirement, data_sources, connection (with --connection), workflow (production only), report_template (when given)
    model.yaml           the semantic model
    checks.yaml          reconciliation checks (production workflow)
    profile.md           the source profile discover wrote or reused
    evidence/            the evidence written by ship, beside the project files
    .spotultra/          state, run log and remediation written by ship
  interactive-reports/<project-id>/
    spotultra.yaml       project, name, workspace, model (the deployed model's dataset GUID), model_workspace (when it differs), model_project, requirement, report_template (when given)
    report.yaml          the interactive report
    dictionary.md        the deployed model as the report may use it
    evidence/            the evidence written by ship, beside the project files
    .spotultra/          state, run log and remediation written by ship
```

## Creating a project

`init --requirement <id> --template <t> --param K=V [--workspace <workspace GUID>]` (the workspace defaults to the one the requirement's connection was discovered in; or `--source-file <file>` in place of `--template` and `--param`, for a source written as M, such as the file a connection's profile records) with `--in-catalog` or `--directory <folder>` creates a model project: its folder named by its GUID in the catalog, with `project.json`, and its files there or, with `--directory`, in `<folder>/semantic-models/<name>/`. The requirement records the choice (`in_catalog` or `directory` in `requirement.json`), so its later projects, such as the report project, are created the same way with neither option (`<folder>/interactive-reports/<name>/`). It is named from the requirement's overview `name`, records the requirement and the data sources its sources items name, and registers the project in the requirement's `projects.json`. `spotultra catalog` proposes the exact command once the requirement is documented and its connection profiled. With `--requirement` and neither `--template` nor `--source-file`, each data source's source is taken from its profiled connection's saved profile. A requirement that links several data sources gets a multi-source project: `spotultra.yaml` holds `sources:`, one entry per data source named from the data source's name (letters and digits), each what `source:` would hold, and one `connections:` entry per data source from its connection's record. `--template NAME=<t>`, `--param NAME.K=V` and `--source-file NAME=<file>` give a source explicitly (unqualified means the first); a data source with no saved profile and no explicit source is refused with both routes.

`init --requirement <id> --model <dataset GUID> [--workspace <workspace GUID>]` creates a report project the same way, bound to the deployed model with that dataset GUID, with `model_project` naming the model project that deploys it. The model project's `ship` prints this command when the model is ready, and `spotultra catalog` proposes it when a built model project has no report project.

## The report template

`report_template` in `spotultra.yaml` names the template the project builds with, by id (a name written by hand also resolves); `init --report-template <id|name>` resolves the name and writes the id, only when the option is given; a project that names none builds with the catalog's default. A model project reads the template's rules too (the companion suffix, the prior-year words, the draft's names), so a report and the model it binds to should name templates that agree on those; `report-template new` copies them from the source template.

## Names

The catalog’s `_settings/naming-conventions.yaml` supplies default item names from the project name. A `name` in `model.yaml` or `report.yaml` overrides the default for that item. When the field is omitted, the shipped patterns produce `{name} Semantic Model` and `{name} Report`. Discovery and probe items use their own patterns, and `discover` writes the default model name into the draft. See [settings](settings.md).

## Records

- `.spotultra/state.json` in each project's catalog folder records what it deployed, by item kind (`semantic_model`, `report`, `discovery`, `probe`): the item's GUID and workspace GUID, its name as a label, definition hashes, refresh ids, bound connections. A deploy creates the item when its kind has no GUID and updates that GUID when it has; `ship` uses it to skip an unchanged model or report. `--replace <kind>=<GUID>` with `--approved-by-user` updates an item this project did not deploy.
- `inventory.json` at the catalog root is the catalog-wide view: one entry per deployed item with its project GUID and kind, requirement, workspace and item GUIDs, its name as a label, and deploy and refresh times. Every deploy and refresh passes through one function that keeps it; `remove-model` drops the entry with the item.
- `evidence/` holds the README, bindings, verify results and the run log table from the last ship. It is in the folder that holds the project files, so with `--directory` it is in that directory, while `.spotultra/` stays in the catalog folder; `remediation.json` lists every failure with its kind and detail.
- `.spotultra/runlog.jsonl` records every project command with its arguments, timing and outcome (`needs_user` for a pause).
- `.spotultra/run/run.json` holds the current run of a command that needs the tenant, and `payload/` the definition its deploy sends ([tenant work](../internals/tenant-work.md)).

## Workflow

`workflow:` in `spotultra.yaml` is `prototype`, the default, or `production`. A prototype stops for review once the model has refreshed and the report has verified. `spotultra workflow production` on an agreed prototype starts hardening. See [the workflow](workflow.md).
