# SpotUltra

SpotUltra builds Power BI semantic models and interactive reports from a business requirement and the source system's documentation, has them deployed to your workspace, refreshed and verified through the Spotultra MCP, and hands you a link to review. The first delivery is a prototype for you and your stakeholders to review; hardening comes after the design is agreed.

## The SpotUltra catalog

The SpotUltra catalog is the one place on your machine that SpotUltra maintains for everything it is given and everything it builds. It is the `catalog` folder inside the Spotultra MCP's data folder (`spotultra-data`): the MCP's setup creates the folder and `spotultra catalog init` writes its scaffolding. `scaffold.json` at its root marks it and records the scaffold version and when it was created. The tenant is the Spotultra MCP's saved tenant, in `spotultra-data/tenant.json`. Every folder under the catalog is named by a GUID; friendly names live inside the files, never in the path.

```
scaffold.json            marks this directory as the catalog: scaffold_version, created_utc
inventory.json           everything SpotUltra has deployed from this catalog: workspace, model and report GUIDs, by project GUID and kind; `ship` and `deploy` write it, `remove-model` drops the item
_settings/               every default the user may change; written from SpotUltra's defaults at `catalog init`, read at run time from here only
  README.md              what each setting holds
  naming-conventions.yaml  how deployed items are named from the project name: `semantic_model`, `report`, `discovery` and `probe` patterns over `{name}`
  report-templates/      how interactive reports look and what they may contain, one directory per template, named by GUID
    report-templates.json  which template is the default, by GUID
    <template-id>/
      report-template.json  the template's record: its GUID, name, created_utc, modified_utc
      theme.yaml         colours, fonts and the brand (company name, logo)
      layout.yaml        where things go on a page: the canvas, the regions and their order, the buttons, the budgets, the tooltip page, the fit estimates
      visuals.yaml       the visual vocabulary of report.yaml and its Power BI mapping
      rules.yaml         the card zero-display companion, the slow-grid warning, the discovery recency gap, the data-label default, the slicer modes, the limits, the behaviours, the prior-year words, the default formats, the model's and the draft's words, the slow-visual threshold
      power-bi-theme.yaml  the Power BI theme written into every report, with slots such as {{colors.ink}} filled from theme.yaml and layout.yaml
      styles.yaml        how each visual the report writer makes is formatted, with the same slots, the button wording and the tooltip page name
      assets/            the template's images for its logo and page background
  _processing/_images/   the example report images the user shared, raw material for any template: manifest.json (example GUID, extension, sha256, shared_utc), _raw/<guid>.<ext> as shared, _stage/<guid>/ with the layered images `spotultra example` made of it and stage.json, every target's status
data-sources/
  mapping.json           data-source id -> the connection ids that reach it (one or many)
  connections/
    <connection-id>/     one folder per Power BI connection, named by its connection id; `spotultra connection add` stores it
      connection.json    the connection as the service reports it, the data source it reaches, tenant, and when it was observed
      profile.md         the data as it actually is through this connection, written by `spotultra connection discover`
      .spotultra/        that discovery's model definition (the deployed model is deleted after profiling), profile.json and draft
  <data-source-id>/      one folder per data source the requirements name, of the kind the user names (for example a database, files, an api, static or streaming data)
    data-source.json     name, aliases, kind, what it is the system of record for; `spotultra data-source` lists them
    raw/                 what was received about it, never modified
      manifest.json      each raw item: sha256, file, kind (document or transcript), name, added_utc, from
      <sha256>.<ext>     a document as handed over; <sha256>.transcript.md holds the user's own words
    extracted/           what a developer needs to know about the source, pulled from raw; every item cites the raw sha256 it came from
      entities/          what one record is: grain, how it is identified
      attributes/        what each field means: type, units, nullability, examples
      relationships/     how entities relate: keys, cardinality, optionality
      codes/             code sets and their labels
      temporal/          date and time semantics: timezone, calendar, effective dating, as-of
      metrics/           metric and KPI definitions the source itself documents
      controls/          control totals, reconciliation figures, quality rules
      operations/        refresh cadence, retention, access, lineage, known issues
                         each holds <kind>.yaml, authored, and <kind>.json, written by `spotultra data-source check`
requirements/
  <requirement-id>/      one folder per business requirement
    raw/                 what was received, never modified
      manifest.json      each raw item: sha256, file, kind (document or transcript), name, added_utc, from
      <sha256>.<ext>     a document as handed over; <sha256>.transcript.md holds the user's own words
    extracted/           what SpotUltra needs from the raw items; every item cites the raw sha256 it came from
      overview/          what the deliverable is: `field: name` (what it will be called), `field: summary` (the executive summary), and any other high-level fact
      objectives/        what the business wants to see or decide, and why
      stakeholders/      who asked, who will use it, who signs off
      questions/         the business questions the output must answer
      definitions/       business terms and KPIs as the business defines them, in words
      rules/             business rules, default scopes, classifications, thresholds
      constraints/       freshness, security, delivery, exclusions, out of scope
      sources/           the source systems and data the requirement names
      acceptance/        how the business will judge it done
                         each holds <kind>.yaml, authored, and <kind>.json, written by `spotultra requirement check`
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

## Extracted items

`extracted/<kind>/<kind>.yaml` is a list of items. Each item has a unique `id`, a `text` stating one fact in a sentence or two, and `sources`, the raw items it came from: `sha256` (a prefix is enough) and optionally `where` inside that item. Data-source items may add `object`, the table or column as the source names it; `codes` items add `labels`, code to label. A requirement's `overview` items carry `field`, what the item states: `name` (one line, the name the project and everything deployed from it take; given once), `summary` (the executive summary; given once), or any other high-level fact that fits no other kind, such as `sponsor`, `scope`, `timeline` or `priority`. Other keys are kept as given. `check` validates the files, with `file:line:col` errors, and writes `<kind>.json`.

```yaml
- id: OV1
  field: name
  text: CRM Sales Analytics
  sources: [{sha256: 9b2e4c7d, where: "title"}]
- id: OV2
  field: summary
  text: One reporting view of pipeline, win rate, lead funnel, account coverage and sales activity for sales, marketing and executives.
  sources: [{sha256: 9b2e4c7d, where: "Business Background"}]
```

Raw items arrive in any form, so nothing is read from them mechanically: the extraction is the one structure SpotUltra works from, and the overview `name` is where a project gets its name.

```yaml
- id: C1
  text: Opportunity stage codes; the first four are open pipeline.
  object: Opportunity.StageCode
  labels: {QUAL: Qualify, DEV: Develop, PROP: Propose, NEG: Negotiate, CW: Closed Won, CL: Closed Lost}
  sources: [{sha256: 3f9c1a2b, where: "Stage codes table"}]
```

A data source is one system; several connections may reach it with different accounts and scopes, so what is known about it is kept once, under the data source, and `mapping.json` lists the connections that belong to it. A document is held once in the whole catalog: `add` refuses content already stored under any data source or requirement. Data sources exist because a requirement names them; the requirement's `sources` items link to them by id, as `data_source`:

```yaml
- id: S1
  text: Pipeline data comes from the CRM.
  data_source: <data-source-id>
  sources: [{sha256: 9b2e4c7d, where: "Data sources"}]
```

 Workspace and workflow are properties of a project, held in its `spotultra.yaml`, not of the catalog.

`_settings/naming-conventions.yaml` is the naming convention for everything deployed from this catalog. Each kind is a pattern over `{name}`, the project name (for a project created from a requirement, the requirement's overview `name`); `{requirement}` is also available. The default names a model `{name} Semantic Model` and a report `{name} Report`, so the two never share a name. `discover` writes the model's name into the draft, a report project's report takes its name from the convention, and `check` refuses a model.yaml or report.yaml whose name departs from it. Edit this file to change the convention; every kind needs a pattern.

Nothing has to be rediscovered from one project to the next, and SpotUltra always knows where its inputs and outputs are.
