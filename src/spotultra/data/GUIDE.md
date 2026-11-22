# SpotUltra authoring guide

SpotUltra generates TMDL/PBIR from YAML, deploys and checks it. Run project commands from their project folder or use `-p <folder>`.

## Workflow

`workflow` in spotultra.yaml defaults to `prototype` (`init --workflow` sets it). Confirm model and report deployment, binding, refresh and visuals, then stop for review. Use `query` to diagnose failures. After design approval, `spotultra workflow production` starts reconciliation. Schedule refresh when the requirement calls for it.

1. Run `spotultra catalog` first for the next step. Start with the requirement and source documentation in the catalog.
2. Read the extracted requirement. `spotultra init --requirement <id> --template <name> --param K=V --workspace <ws>` creates the model project. The source is M: start from a `spotultra sources` template (`custom` for any Power Query source) and set its parameters, or write `source_m`, `list_m` and `table_m`. Init prints `table_m` and same-named workspace items. For an intended overwrite, use `--replace` on discovery and each ship. For a distinct item, choose a different project name with `init --name`.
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
name: Sales Analytics  # project name; the naming convention derives the model and report names
workspace: <workspace GUID>
source:
  template: adls-delta  # spotultra sources
  params: {SourceUrl: "https://acct.dfs.core.windows.net/container/path"}
  sample_rows: 100000  # set if large
connection: <connection GUID>  # binds a model's only source
connections: [{type: <type>, path: <path>, connection: <GUID>}]  # per source, from `spotultra connections`
workflow: prototype  # default; production adds checks, reconciliation and schedule
theme: {colors: {accent: "#1B8CF5"}}  # optional overrides, or a file
```

Custom source: supply `parameters`, `source_m` (one connector call), `list_m` (a table from `Source` with unique `Name` plus any `list_columns`) and `table_m` (one table from `Source`, with `{{Name}}` in text, `#"..."` or as a value).

## model.yaml

```yaml
name: Sales Analytics  # the draft's; keep it
culture: en-US  # optional; model culture and default parsing culture
expressions:  # optional shared M (Source is injected)
  Clean: '(t as table) => Table.SelectRows(t, each [Amount] <> null)'
tables:
  Customer:  # declarative: M generated
    desc: One row per customer.
    source: customer  # a table listed in profile.md, or a mapping of its list columns
    columns:
      Customer ID: {from: cust_id, type: int64, hidden: true}
      Customer: {from: name}  # `from` defaults to the column name
      Joined: {from: joined, type: date, culture: en-GB, format: dd/MM/yyyy}  # format = how text is parsed
      Tier Code: {from: tier, folder: Codes}
      Tier: {from: tier, labels: {G: Gold, S: Silver}, else: Other, else_sort: last}  # + a hidden sort column
      Is Gold: {m: '[Tier Code] = "G"', type: boolean}  # Power Query over declared columns
      Orders: {type: int64, expr: "COUNTROWS(RELATEDTABLE(Sales))"}  # DAX: needs a relationship
  Sales:
    m: |  # raw Power Query for joins or custom logic
      let S = Clean(Source{[Name = "sales"]}[Content]) in S
    columns: {Customer ID: int64 hidden, Amount: decimal, Ship Date: date}
measures:  # in the hidden measures table
  - {name: Revenue, expr: "SUM(Sales[Amount])", format: "\\$#,0", folder: Sales, desc: "Invoiced amount, USD."}
relationships:
  - Sales[Customer ID] -> Customer[Customer ID]
  - Sales[Ship Date] -> Date[Date] inactive  # use with USERELATIONSHIP
```

Model keys: name, culture, expressions, tables, measures, relationships, measures_table, compare (`prior_year: [measures]` adds the prior-year measures the template names). Table keys: m or source, columns, measures, hidden, desc. Column keys: type, expr, format, hidden, folder, category, summarize, sort_by, desc; with `source:` also from, m, culture, strict, labels (sorted in the order written), else, else_sort (first or last). Measure keys: name, expr, format, folder, hidden, desc. Types: string, int64, double, decimal, date, datetime, boolean.

Use column `m:` for row-level Power Query over declared columns. Use DAX `expr` for relationship-dependent values (`RELATED`, `LOOKUPVALUE`), or `check` warns. In an `m:` table add an M step.

`source:` tables: the template's `Source` and parameters are added from spotultra.yaml unless model.yaml defines `Source`. Generated M trims text, turns "" into null, converts datetimezone to UTC, parses text with `culture`/`format`, and nulls conversion errors unless `strict: true`. `labels:` keys match the code column literally (`NO`, `010` stay text), typed like it; text compares case-insensitively. Blank codes get `else`; without `else`, unmapped codes show as themselves, sorted after the labels. Templates with extra list columns (sql: Schema, Item) need `discover` first or a mapping.

The draft relates Date to each fact date. Use `USERELATIONSHIP` for secondary dates.

The draft includes the template’s freshness measure. When profile.md shows different file-write and latest data dates, choose the requirement’s as-of date and explain it.

## Interactive report project

A semantic model and its interactive reports are separate projects. The model project ends when the model is deployed and refreshed; each report binds to that deployed model from its own project under `projects/interactive-reports/`, so a report can be added, revised and shipped without touching the model, and a model project never holds report.yaml.

`spotultra init --requirement <id> --model <dataset GUID> --workspace <workspace GUID>` with `--in-catalog` or `--directory <folder>` (add `--model-workspace <model workspace GUID>` when the model is elsewhere) writes the report project; its `spotultra.yaml` records `model`, `requirement` and `model_project`. From that folder: `spotultra dictionary` reads the deployed model into dictionary.md, the fields the report may use; write `report.yaml`, then run `spotultra check` against the deployed model and `spotultra ship` to deploy the bound report.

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
- Page/visual filters: `Table[Column] = v`, `in a, b`, `not in a, b`. Match the column type.
- Fields: comma-separated or YAML list (quote `Table[Column]`). Use a list for `{Measure: Label}`.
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
- Call each connector once in `Source` using an existing connection’s path. Tables navigate from `Source`.
- Measures are additive at their own grain only; never sum a header value after joining to its lines.
- One active path between two tables; role-playing dates use inactive relationships plus `USERELATIONSHIP`, or `TREATAS`.
- Never end a measure with `+ 0` (tables then cross-join). A measure in a boolean CALCULATE filter must go in a VAR first.
- Prefix DAX variables with `_` (`VAR _asOf`) to avoid names reserved at deployment (MINA, DATE, STATUS, ID).
- State each metric’s required date in its description and visual title.
- Never handle credentials. Create a missing connection through the Spotultra MCP under the human's authorization, then `connection add`.
- Unmatched foreign keys add a blank row to `VALUES`/`COUNTROWS`. Use `DISTINCTCOUNT` of the key or exclude `ISBLANK`.
- Slicers can only narrow page filters. To let readers widen a default scope, include an unfiltered page.
- `labels:` can group several codes under one label and sort position.
- Explain data-driven empty visuals without another query or ship. For counts, bind cards to the template’s zero-display companion.
- A grid with no measure and columns from several tables runs for minutes (`check` warns): add a measure.
- Verify cannot see rendering; give the user the URL.
