# SpotUltra

SpotUltra builds Power BI semantic models and interactive reports from a business requirement and the source system's documentation, has them deployed to your workspace, refreshed and verified through the Spotultra MCP, and hands you a link to review. The first delivery is a prototype for you and your stakeholders to review; hardening comes after the design is agreed.

## The SpotUltra catalog

The SpotUltra catalog is the one place on your machine that SpotUltra maintains for everything it is given and everything it builds. It is the `catalog` folder inside the Spotultra MCP's data folder (`spotultra-data`): the MCP's setup creates the folder and `spotultra catalog init` writes its scaffolding. `scaffold.json` at its root marks it and records the scaffold version and when it was created. The tenant is the Spotultra MCP's saved tenant, in `spotultra-data/tenant.json`. Every folder under the catalog is named by a GUID; friendly names live inside the files, never in the path.

```
scaffold.json            marks this directory as the catalog: scaffold_version, created_utc
inventory.json           everything SpotUltra has deployed from this catalog: workspace, model and report GUIDs, by project GUID and kind; `ship` and `deploy` write it, `remove-model` drops the item
_settings/               catalog settings the user may change; written from SpotUltra's defaults at `catalog init`, read at run time from here only
  README.md              what each setting holds
  discovery.yaml           `sample_rows`: the rows `discover` reads of each table
  naming-conventions.yaml  how deployed items are named from the project name: `semantic_model`, `report`, `discovery` and `probe` patterns over `{name}`
  _processing/_images/   the example report images the user shared, raw material for any template: manifest.json (example GUID, extension, sha256, shared_utc), _raw/<guid>.<ext> as shared, _stage/<guid>/ with the layered images `spotultra example` made of it and stage.json, every target's status
profiling/               how each kind of source is profiled inside Fabric: one JSON source file per kind of source, holding the questions in that source's language
  README.md              how to add a kind of source: copy the nearest shipped file, check it, and record it as proven once the user accepts its results
  shipped/               SpotUltra's source files; `catalog init` rewrites them, with README.md
    manifest.json        each Fabric connection type: its source file, the Copy step's source object (`slot`), the `structure` its stored profile has and whether it is proven; `structures` names each structure's content folders
  user/                  the source files the user adds, never rewritten; an entry here wins over a shipped one for the same connection type
    manifest.json        the same entries and any structures of the user's own, each named unlike every shipped one; `spotultra profile-source proven` records one as proven
  .spotultra/
    state.json           the profiling workspace in Fabric: its lakehouse, which keeps one profile per connection under Files/profiles, its notebook, and the human's authorization for it
data-sources/
  mapping.json           data-source id -> the connection ids that reach it (one or many)
  connections/
    <connection-id>/     one folder per Power BI connection, named by its connection id; `spotultra connection add` stores it
      connection.json    the connection as the service reports it, the data source it reaches, tenant, and when it was observed
      profile.md         the data as it actually is through this connection, written by `spotultra connection discover`
      .spotultra/        that discovery's model definition (the deployed model is deleted after profiling), profile.json and draft
  <data-source-id>/      one folder per data source the requirements draw on, of the kind the material or the user names (for example a database, files, an api, static or streaming data)
    data-source.json     name, aliases, kind, what it is the system of record for; `spotultra data-source` lists them
    raw/                 what was received about it, never modified
      manifest.json      each raw item: sha256, file, kind (document or transcript), name, added_utc, from
      <hash>.<ext>       a document as handed over; <hash>.transcript.md holds the user's own words. <hash> is the start of the item's sha256, the whole of it only if that start is taken; manifest.json names each file
requirements/
  <requirement-id>/      one folder per business requirement
    requirement.json     its name (what the deliverable is called; it names the project) and the data sources it draws on; `spotultra requirement set` changes them
    raw/                 what was received, never modified
      manifest.json      each raw item: sha256, file, kind (document or transcript), name, added_utc, from
      <hash>.<ext>       a document as handed over; <hash>.transcript.md holds the user's own words. <hash> is the start of the item's sha256, the whole of it only if that start is taken; manifest.json names each file
    projects.json        the semantic-model and interactive-report project guids built from this requirement
    feedback/            stakeholder review rounds, one file per round
projects/
  semantic-models/
    <project-id>/        one folder per semantic model project, named by its GUID, wherever its files are
      project.json       the project's GUID, its kind and the directory its files are in (this folder, or one the user chose)
      spotultra.yaml     project (its GUID), name, requirement, data_sources (GUIDs), source (the M: its own, from `--source-file`, or a template and params), connection (GUID) or connections (per data source), workspace (GUID), workflow
      model.yaml         the semantic model
      checks.yaml        reconciliation checks (production workflow)
      .spotultra/        state, evidence, run log and remediation, and the current run's record, request files and payloads, always here
  interactive-reports/
    <project-id>/        one folder per interactive report project, named by its GUID, wherever its files are
      project.json       the project's GUID, its kind and the directory its files are in
      spotultra.yaml     project (its GUID), name, requirement, model (the deployed semantic model's dataset GUID), model_project (its project guid), workspace (GUID), workflow
      report.yaml        the interactive report; never in a semantic model project
      .spotultra/        state, evidence, run log and remediation, and the current run's record, request files and payloads, always here
```

The catalog’s shared capabilities are grouped by artifact type:

```
capabilities/
  interactive-reports/
    visual-authoring/    index.yaml and per-visual YAML definitions of supported appearance slots and palette mappings
```

Report templates are stored at the data folder root, beside `catalog/`:

```
_templates/interactive-reports/      how interactive reports look and what they may contain, one directory per template, named by GUID
  report-templates.json  which template is the default, by GUID
  <template-id>/
    report-template.json  the template's record: its GUID, name, created_utc, modified_utc
    theme.yaml         colours, fonts and the brand (company name, logo)
    layout.yaml        where things go on a page: the canvas, the regions and their order, the buttons, the budgets, the tooltip page, the fit estimates
    visuals.yaml       the visual vocabulary of report.yaml and its Power BI mapping
    rules.yaml         the card zero-display companion, the slow-grid warning, the data-label default, the slicer modes, the limits, the behaviours, the prior-year words, the default formats, the model's and the draft's words, the slow-visual threshold
    power-bi-theme.yaml  the Power BI theme written into every report, with slots such as {{colors.ink}} filled from theme.yaml and layout.yaml
    styles.yaml        how each visual the report writer makes is formatted, with the same slots, the button wording and the tooltip page name
    assets/            the template's images for its logo and page background
```

A data source is one system; several connections may reach it with different accounts and scopes, so what is known about it is kept once, under the data source, and `mapping.json` lists the connections that belong to it. A document is held once in the whole catalog: `add` refuses content already stored under any data source or requirement. Data sources exist because a requirement draws on them; its `requirement.json` links them by id.

 Workspace and workflow are properties of a project, held in its `spotultra.yaml`, not of the catalog.

`_settings/naming-conventions.yaml` is the naming convention for everything deployed from this catalog. Each kind is a pattern over `{name}`, the project name (for a project created from a requirement, the requirement's `name`); `{requirement}` is also available. The default names a model `{name} Semantic Model` and a report `{name} Report`, so the two never share a name. `discover` writes the default model name into the draft. An explicit `name` in `model.yaml` or `report.yaml` overrides the convention for that item. Edit this file to change the convention; every kind needs a pattern.

Nothing has to be rediscovered from one project to the next, and SpotUltra always knows where its inputs and outputs are.
