# SpotUltra authoring guide

SpotUltra generates TMDL/PBIR from YAML, deploys and checks it. Run project commands from their project folder or use `-p <folder>`.

## Workflow

`workflow` in spotultra.yaml defaults to `prototype` (`init --workflow` sets it). Confirm model and report deployment, binding, refresh and visuals, then stop for review. Use `query` to diagnose failures. After design approval, `spotultra workflow production` starts reconciliation. Schedule refresh when the requirement calls for it.

1. No build brief? Run `spotultra catalog` first. Else go to step 2.
2. Read the requirement. The source is M for whatever connector reaches it: put its `source` keys (below) in a file and run `spotultra init --requirement <id> --source-file <file> --workspace <ws>`. A `spotultra sources` template is a starting point (`--template <name> --param K=V`). Init prints `table_m` and same-named workspace items. To overwrite a same-named item, pass `--replace` to discovery and each ship; for a distinct one, give `init --name` another name.
3. `spotultra discover` writes `profile.md` and a model draft. It tries project sources in order, then tenant connections in registration order. First saved profile of the same source wins (connection ID/date printed); otherwise it profiles live. `init --connection` selects the live binding. Read the profile, draft and printed model guide, then documented metrics, codes and controls. Open other source documents for requirement details or failed checks. Do not query the Discovery model.
4. Rename, drop and label fields, activate one date per fact table and add measures. In production, write `checks.yaml`. Run `spotultra ship --until model` to check, deploy, bind, refresh and evaluate measures and checks. If none binds, name the connection's GUID as `connection`. Diagnose a failure with one `query "<DAX>"` (`EVALUATE` is added; use `ROW("v", <expr>)` for a scalar). Fix and ship again. Unchanged stages skip.
5. Follow the model ship's `next` command to create a separate report project (`guide report-project`). In its folder, run `spotultra dictionary`, write `report.yaml`, then `spotultra ship` to deploy the bound report, verify its visuals and write evidence.
6. Verify prints counts and failures. Fix and ship again (`--from report|verify` resumes). Finish with no column, measure or visual errors and every check passing.
7. At prototype review (`guide review`), give the user the URL, IDs, pages and decisions. Wait for their review.

`guide -p .` prints the workflow until discovery writes model.yaml, then the current step. `guide model|report-project|report|review|hardening` opens one section.

Errors identify `file:line:col`.

## spotultra.yaml

```yaml
project: <project GUID>  # written by init
name: Sales Analytics  # the naming convention derives item names from it
workspace: <workspace GUID>
source:  # the M, from `--source-file`; or {template: <name>, params: {...}}
  parameters: {Server: {about: the server}}
  params: {Server: sql.example.com}
  source_m: Sql.Database(Server, "Sales")  # e.g.; the `Source` expression
  list_m: Table.SelectRows(Source, each [Kind] = "Table")
  table_m: Source{[Name = "{{Name}}"]}[Data]
  sample_rows: 1000  # rows per table; default
connection: <connection GUID>  # binds a model's only source
connections: [{type: <type>, path: <path>, connection: <GUID>}]  # per source, from `spotultra connections`
workflow: prototype  # or production
theme: {colors: {accent: "#1B8CF5"}}  # optional overrides, or a file
```

`list_m` is a table from `Source` with unique `Name` plus any `list_columns`; `table_m` is one table from `Source`, with `{{Name}}` in text, `#"..."` or as a value.

Several sources: `sources:` in place of `source:`, one entry per short name holding what `source:` holds (`ERP: {template: adls-delta, params: {SourceUrl: ...}}`), and a `connections:` entry each; `init --requirement` writes both from the profiled connections. The first is `Source` with its parameters as named; another, ERP, is `ERP_Source` with `ERP_SourceUrl`. `discover` merges each source's connection profile.

## model.yaml

```yaml
name: Sales Analytics  # the draft's; keep it
culture: en-US  # optional; model and default parsing culture
expressions:  # optional shared M (Source is injected)
  Clean: '(t as table) => Table.SelectRows(t, each [Amount] <> null)'
tables:
  Customer:  # the default
    desc: One row per customer.
    source: customer  # a table in profile.md, or a mapping
    columns:
      Customer ID: {from: cust_id, type: int64, hidden: true}
      Customer: {from: name}  # `from` defaults to the column name
      Joined: {from: joined, type: date, culture: en-GB, format: dd/MM/yyyy}  # format: parses source date text; elsewhere display
      Tier Code: {from: tier, folder: Codes}
      Tier: {from: tier, labels: {G: Gold, S: Silver}, else: Other, else_sort: last}  # + a hidden sort column
      Is Gold: {m: '[Tier Code] = "G"', type: boolean}  # M over declared columns
      Orders: {type: int64, expr: "COUNTROWS(RELATEDTABLE(Sales))"}  # DAX: needs a relationship
  Sales:
    m: |  # to join, union or reshape
      let S = Clean(Source{[Name = "sales"]}[Content]) in S
    columns: {Customer ID: int64 hidden, Amount: decimal, Ship Date: date}
measures:  # in the hidden measures table
  - {name: Revenue, expr: "SUM(Sales[Amount])", format: "\\$#,0", folder: Sales, desc: "Invoiced amount, USD."}
  - name: Revenue per Customer
    expr: |  # multi-line: block style, never `|` inside {...}
      DIVIDE([Revenue], DISTINCTCOUNT(Sales[Customer ID]))
relationships:
  - Sales[Customer ID] -> Customer[Customer ID]
  - Sales[Ship Date] -> Date[Date] inactive  # use with USERELATIONSHIP
```

<!-- model keys -->

Default to `source:` (one source entity; renames, types, labels); use `m:` only to join, union or reshape. Both mix in one model. Row-level logic: column `m:`, or an M step in an `m:` table. Look up another table's value by relationship or DAX `expr` (`RELATED`, `LOOKUPVALUE`), not in M.

`source:` tables read the first source; `from_source: ERP` reads source ERP with the same keys. Each source's expression and parameters come from spotultra.yaml unless model.yaml defines it. Generated M types columns by `culture` (an unconvertible value is an error); a date or datetime `format` also trims text, nulls "" and converts datetimezone to UTC. `labels:` keys match the code column literally (`NO`, `010` stay text), typed like it; text ignores case. Blank codes get `else`; without it, unmapped codes show as themselves, after the labels. Templates with extra list columns (sql: Schema, Item) need `discover` first or a mapping.

The draft relates Date to each fact date. Use `USERELATIONSHIP` for secondary dates.

The draft includes the template’s freshness measure. When profile.md shows different file-write and latest data dates, choose the requirement’s as-of date and explain it.

## Interactive report project

A semantic model and its interactive reports are separate projects. The model project ends when the model is deployed and refreshed; each report binds to that deployed model from its own project under `projects/interactive-reports/`, so a report can be added, revised and shipped without touching the model, and a model project never holds report.yaml.

`spotultra init --requirement <id> --model <dataset GUID> --workspace <workspace GUID>` (add `--model-workspace <model workspace GUID>` when the model is elsewhere) writes the report project; its `spotultra.yaml` records `model`, `requirement` and `model_project`. From that folder: `spotultra dictionary` reads the deployed model into dictionary.md, the fields the report may use; write `report.yaml`, then run `spotultra check` against the deployed model and `spotultra ship` to deploy the bound report.

## report.yaml

```yaml
banner: Data As-Of Label  # optional footer-banner measure for region-based layouts; fixed-slot pages omit it
pages:
  - name: Overview
    subtitle: Active customers only
    filters: ["Customer[Status] = Active"]
    slicers: ['Date[Date]', 'Customer[Segment] list "Segment"']
    figures: [Revenue, {Margin %: Margin}]  # measure or {measure: label}
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: Revenue
        sort: Revenue desc
      - table: Top customers
        values: Customer[Customer], Revenue, Orders
        width: 2  # relative emphasis within its row
```

Report keys: name, banner (measure or {measure, color: color measure}), pages. Page keys: name, subtitle, headline (text measure), filters, slicers, figures, strip (grouped figures), visuals, views, open, tooltip, drillthrough (Table[Column]), hidden, headers, controls.
- Bind the listed IDs on each page: `headers: {updated: Last Refresh}`, `controls: {details: {type: page, target: Details}, return_button: {type: back}}`.
- A table can use a chart-styled visual slot. It uses table defaults and keeps the slot's container styling. For table or matrix bars, set `databars: true`. For per-column styling in a template slot, see `spotultra example --steps databars`.
- Slicer: `'Table[Column] [mode] ["Label"] [= default]'`. See template modes above.
- Filters: `Table[Column] = v`, `in a, b`, `not in a, b`; visuals also `Measure > 0`. Match types.
- Fields: comma-separated string or list of quoted `Table[Column]`; `{Measure: Label}` needs a list.
- Quote values containing `: `.
- Card reference labels: `{Revenue: Sales, with: [Orders, {Target: Goal, detail: Attainment}]}`.
- Composite figure: `{Revenue: Sales, components: {badge: Status, track: {value: Revenue, remaining: Remaining Target}}}`. Bind every listed dynamic child of that figure to dictionary measures.
- `top: 10 by Revenue` keeps the top rows; `labels:` overrides the default; `reference: Measure` draws a line across a chart.

- `views:` a list of `{name, visuals}`, chart sets switched by buttons. `open: [Page]` adds a button there and a return button. `tooltip: {figures, visuals}` is the charts' hover page.
- Use `check` for actual fit. Split overflow across pages or supported `views`.

## Prototype review

The prototype is done when the model and report are deployed, the report is bound and the model has refreshed, with no column, measure or visual errors. Stop there. Do not confirm figures with `query` or reconcile them against documented totals before the review; that is production work, and the figures may change with the design. The user reviews the report in the Power BI service, so the hand-back carries no figures: the URL, the ids, the pages and the decisions taken. Tell the user: the report URL and the model and report ids, the pages and what each answers, the decisions you took where the requirement, the documentation or the data left a choice (as-of date, time zones, scopes, labels), and anything you left out and why. Do not run reconciliations, write checks, set a schedule or audit further: the user may change metrics, scope, layout or pages, and hardening what changes is wasted.

Revisions: edit model.yaml or report.yaml and `spotultra ship` again; unchanged stages skip and the same items are updated. When the user agrees on the prototype and asks for hardening, run `spotultra workflow production`; it prints the next steps.

## Production hardening

A `workflow: production` project: from `init --workflow production`, or `spotultra workflow production` on a prototype the user has agreed on.

1. Write `checks.yaml` (below): the documented control totals (`source: documentation`), one row count per table and the code sets (`source: structural`), and the requirement's decisions (`source: requirement`). About 50; every ship runs them all.
2. `spotultra ship --until model` runs them. A failed check: compare with the data in one `query`, fix the model or the check, ship again. Where the data contradicts a document, follow the data, say so in the `desc`, and keep the decision as a check.
3. `spotultra ship` once every check passes; the model project's evidence README lists the checks beside the bindings and refresh, the report project's lists the visuals.
4. A refresh schedule only when the requirement names one: `configure_refresh_schedule` on the Spotultra MCP's spotultra/cli server, with the model's workspace and dataset GUIDs and `timezone` (a Windows time-zone id), `time` (HH:00 or HH:30) and `days`.
5. Done when every check passes, `check` prints no warnings and there are no column, measure or visual errors. Report the evidence folder to the user.

## checks.yaml

```yaml
- {name: total revenue, dax: "[Revenue]", expect: 1234567.89, tolerance: 0.01, source: documentation}
- {name: active customers, dax: "CALCULATE(COUNTROWS(Customer), Customer[Status] = \"Active\")", expect: 412, source: requirement}
- {name: tier codes, column: "Customer[Tier Code]", in: [G, S, B], blank: true, source: structural}  # BLANK counts as a value unless blank: true (`in:` only)
- {name: revenue per tier, dax: "[Revenue]", by: "Customer[Tier]", expect: nonblank, source: structural}
```

A fact about the data is a check, not a `query`. `source` is documentation, structural or requirement. `dax` checks also take `in` or `between`. Keep to the documented control totals, one row count per table and the requirement's decisions (about 50; every ship runs them all, `check` warns past 60).

## Rules that save iterations

- If documentation and data disagree, follow the data and say so. Value counts compare text case-insensitively.
- Tables navigate from `Source`, or another source with `from_source:`. Conform sources with relationships or a `dax:` table, never M that merges two connections (refresh fails the privacy firewall).
- Measures are additive at their own grain only; never sum a header value after joining to its lines.
- One active path between two tables; role-playing dates use inactive relationships plus `USERELATIONSHIP`, or `TREATAS`.
- Never end a measure with `+ 0` (tables then cross-join). A measure in a boolean CALCULATE filter must go in a VAR first.
- Prefix DAX variables with `_` (`VAR _asOf`) to avoid names reserved at deployment (MINA, DATE, STATUS, ID).
- State each metric’s required date in its description and visual title.
- Never handle credentials. For a missing connection, follow `capabilities sources connect`, then `connection add`.
- Unmatched foreign keys add a blank row to `VALUES`/`COUNTROWS`. Use `DISTINCTCOUNT` of the key or exclude `ISBLANK`.
- Slicers can only narrow page filters. To let readers widen a default scope, include an unfiltered page.
- `labels:` can group several codes under one label and sort position.
- Explain data-driven empty visuals without another query or ship. Count cards show 0, not blank.
- A grid with no measure and columns from several tables runs for minutes (`check` warns): add a measure.
- Verify cannot see rendering; give the user the URL.
