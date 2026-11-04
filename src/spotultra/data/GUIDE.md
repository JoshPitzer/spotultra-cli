# SpotUltra authoring guide

Build a Power BI model and report for any source from four small YAML files; SpotUltra generates TMDL/PBIR, deploys and checks them.

Run `spotultra` (`pip install -e <path>`) or `<path>/.venv/bin/spotultra`.

## Workflow

`workflow:` in spotultra.yaml is `prototype` (default; `init --workflow` sets it) or `production`. A prototype is the first pass: model and report deployed, bound and refreshed, then handed to the user for review with no checks, reconciliation or schedule, because what you build is your reading of the requirement and hardening it before the user agrees is wasted. A prototype confirms the deploy, the refresh and the visuals, nothing more: do not query figures against the documentation or reconcile; `query` diagnoses a failure. `spotultra workflow production` starts hardening once they do.

1. `spotultra catalog` first: it reports where things stand and the next step; requirement and source documentation must be in the catalog first.
2. Read the requirement's extracted items; documentation is read after the draft. `spotultra init --requirement <id> --template <name> --param K=V --workspace <ws>` writes `spotultra.yaml` in a folder (templates: `spotultra sources`); set parameters to an existing connection's path. It prints the template's `table_m` and same-named workspace items; to overwrite those pass `--replace` to `discover` and every `ship`, otherwise change `name`.
3. `spotultra discover` writes `profile.md` (types, nulls, ranges, values, parse hints, joins) and a `model.yaml` draft (typed columns, keys, joins, Date and freshness tables) and prints the model guide. Read profile.md and the draft. From the source documentation read the metric definitions, code labels and control totals only; open another document only when the requirement names it or a check fails. Do not query the Discovery model.
4. Rename, drop and label per the requirement, activate one date per fact table, add measures (in production also write `checks.yaml`), then `spotultra ship --until model`: offline `check`, deploy, bind data sources to existing connections, refresh, evaluate every measure and check. No matching connection: nothing refreshes; fix the path or ask the user. A failure: compare with the data in one `query "<DAX>"` (`EVALUATE` added; scalars as `ROW("v", x)`), fix the model or check, `ship` again; unchanged stages skip.
5. The report is a project of its own on the deployed model (`guide report-project`): the model ship's `next` line gives the `init --requirement <id> --model "<name>" --workspace <ws>` command; from the new folder, `spotultra dictionary`, write `report.yaml`, `spotultra ship` (deploys the report bound to the model, verifies every visual, writes evidence). Never put report.yaml in the model project.
6. Verify prints counts and failures. Fix and `ship` again (`--from report|verify` resumes). Done: no column, measure or visual errors, every check passing.
7. Prototype: STOP (`guide review`): give the user the URL, ids, what was built and your decisions; wait for their review.

`guide -p .` prints this workflow until `discover` has written model.yaml, then the current step; `guide model|report-project|report|review|hardening` prints one.

Errors read `file:line:col: message`. Deploys overwrite this project's items only; others need `--replace`.

## spotultra.yaml

```yaml
name: Sales Analytics  # project name; in a catalog, _settings/naming-conventions.yaml derives the model and report names from it
workspace: My Workspace  # name or id
source:
  template: adls-delta  # spotultra sources
  params: {SourceUrl: "https://acct.dfs.core.windows.net/container/path"}
  sample_rows: 100000  # optional
connection: My ADLS connection  # optional, when several connections match
workflow: prototype  # default; production adds checks, reconciliation and schedule
theme: {colors: {accent: "#1B8CF5"}}  # optional overrides, or a file
```

Without a template: give `parameters`, `source_m` (one connector call over the parameters), `list_m` (from `Source`, a table with a unique `Name` column plus any `list_columns`) and `table_m` (one table from `Source`; `{{Name}}` is substituted inside M text literals).

## model.yaml

```yaml
name: Sales Analytics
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
      Tier: {from: tier, labels: {G: Gold, S: Silver}, else: Other, else_sort: last}  # + hidden 'Tier Sort'
      Is Gold: {m: '[Tier Code] = "G"', type: boolean}  # Power Query over declared columns
      Orders: {type: int64, expr: "COUNTROWS(RELATEDTABLE(Sales))"}  # DAX: needs a relationship
  Sales:
    m: |  # raw Power Query for joins or custom logic
      let S = Clean(Source{[Name = "sales"]}[Content]) in S
    columns: {Customer ID: int64 hidden, Amount: decimal, Ship Date: date}
measures:  # in a hidden _Measures table
  - {name: Revenue, expr: "SUM(Sales[Amount])", format: "\\$#,0", folder: Sales, desc: "Invoiced amount, USD."}
relationships:
  - Sales[Customer ID] -> Customer[Customer ID]
  - Sales[Ship Date] -> Date[Date] inactive  # use with USERELATIONSHIP
```

Model keys: name, culture, expressions, tables, measures, relationships, measures_table, compare (`prior_year: [measures]` adds `X Prior Year`, `X vs Prior Year`). Table keys: m or source, columns, measures, hidden, desc. Column keys: type, expr, format, hidden, folder, category, summarize, sort_by, desc; with `source:` also from, m, culture, strict, labels, else, else_sort. Measure keys: name, expr, format, folder, hidden, desc. Types: string, int64, double, decimal, date, datetime, boolean.

Derived columns: a row-level value is a column `m:`, one Power Query expression over the declared columns; `expr` (DAX) only when it needs a relationship (`RELATED`, `LOOKUPVALUE`), else `check` warns. In an `m:` table, add a step to its M.

`source:` tables: the template's `Source` and parameters are added from spotultra.yaml unless model.yaml defines `Source`. Generated M trims text, turns "" into null, converts datetimezone to UTC, parses text with `culture`/`format`, and nulls conversion errors unless `strict: true`. `labels:` keys match the code column literally (`NO`, `010` stay text), typed like it; text compares case-insensitively. Blank codes get `else`; without `else`, unmapped codes show as themselves, sorted after the labels. Templates with extra list columns (sql: Schema, Item) need `discover` first or a mapping.

The draft's Date table relates to each fact date; secondary dates stay inactive for `USERELATIONSHIP`.

Freshness: the draft's Source Freshness table gives `Source Refreshed UTC`. profile.md's Data recency compares the file write date with the latest data date; when they differ, the as-of date is a requirement decision: say which you anchor to.

## Interactive report project

A semantic model and its interactive reports are separate projects. The model project ends when the model is deployed and refreshed; each report binds to that deployed model from its own project under `projects/interactive-reports/`, so a report can be added, revised and shipped without touching the model, and a model project never holds report.yaml.

`spotultra init --requirement <id> --model "<deployed model name>" --workspace <ws>` (add `--model-workspace` when the model is elsewhere) writes the report project; its `spotultra.yaml` records `model`, `requirement` and `model_project`. From that folder: `spotultra dictionary` reads the deployed model into dictionary.md, the fields the report may use; write `report.yaml`; `spotultra check`; `spotultra ship`. Nothing in a report project builds, deploys or refreshes the model.

## report.yaml

```yaml
name: Sales Analytics
banner: Data As-Of Label  # optional measure shown top-right on every page
pages:
  - name: Overview
    subtitle: Active customers only
    filters: ["Customer[Status] = Active"]
    rows:
      - slicers: ['Date[Date]', 'Customer[Segment] list "Segment"']
      - cards: [Revenue, {Margin %: Margin}]  # measure or {measure: label}
      - visuals:
          - bar: Revenue by segment
            category: Customer[Segment]
            values: Revenue
            sort: Revenue desc
          - table: Top customers
            values: Customer[Customer], Revenue, Orders
            width: 2  # relative width
```

Report keys: name, banner (measure, or {measure, color: color measure}), theme, size, pages. Page keys: name, subtitle, headline (a text measure), filters, rows, views, open, tooltip, drillthrough (Table[Column]), hidden. Row keys: one of slicers, cards, strip (two to six related figures in one card), visuals.
- Slicer: `'Table[Column] [between|dropdown|list] ["Label"] [= default]'`; between for dates, else dropdown.
- Filter (page or visual): `Table[Column] = v`, `in a, b`, `not in a, b`; values typed as the column.
- Field lists: comma-separated, or a YAML list of quoted strings (quote `Table[Column]` in `[...]`); `{Measure: Label}` renames a column.
- `with: [Measure, {Measure: Title, detail: Measure}]` on a card adds up to three reference labels: few headline cards, comparisons as charts.
- `top: 10 by Revenue` keeps the top rows by a measure; `labels: false|true` overrides the label default; `reference: Measure` adds a line across a chart.

- `views:` a list of `{name, rows}`, row sets switched by buttons; rows above stay. `open: [Page]` adds a footer button there and a return button. `tooltip:` rows make the charts' hover page.
- A page is one 1280 x 720 canvas; `check` rejects more than 12 cards and visuals, or more than 6 charts and tables, showing at once: keep headline cards in `rows`, group the rest into `views`. Three slicers or fewer sit in the header. A card label fits about 21 characters and a strip label about 23; `check` names the limit.

## Prototype review

The prototype is done when the model and report are deployed, the report is bound and the model has refreshed, with no column, measure or visual errors. Stop there. Do not confirm figures with `query` or reconcile them against documented totals before the review; that is production work, and the figures may change with the design. The user reviews the report in the Power BI service, so the hand-back carries no figures: the URL, the ids, the pages and the decisions taken. Tell the user: the report URL and the model and report ids, the pages and what each answers, the decisions you took where the requirement, the documentation or the data left a choice (as-of date, time zones, scopes, labels), and anything you left out and why. Do not run reconciliations, write checks, set a schedule or audit further: the user may change metrics, scope, layout or pages, and hardening what changes is wasted.

Revisions: edit model.yaml or report.yaml and `spotultra ship` again; unchanged stages skip and the same items are updated. When the user agrees on the prototype and asks for hardening, run `spotultra workflow production`; it prints the next steps.

## Production hardening

A `workflow: production` project: from `init --workflow production`, or `spotultra workflow production` on a prototype the user has agreed on.

1. Write `checks.yaml` (below): the documented control totals (`source: documentation`), one row count per table and the code sets (`source: structural`), and the requirement's decisions (`source: requirement`). About 50; every ship runs them all.
2. `spotultra ship --until model` runs them. A failed check: compare with the data in one `query`, fix the model or the check, ship again. Where the data contradicts a document, follow the data, say so in the `desc`, and keep the decision as a check.
3. `spotultra ship` once every check passes; the model project's evidence README lists the checks beside the bindings and refresh, the report project's lists the visuals.
4. A refresh schedule only when the requirement names one: `spotultra schedule --timezone <Windows time-zone id> [--time HH:00] [--days ...]`.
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
- The model calls each connector once, in `Source`, with parameters set to an existing connection's path; tables navigate from `Source`; other paths are refused.
- Measures are additive at their own grain only; never sum a header value after joining to its lines.
- One active path between two tables; role-playing dates use inactive relationships plus `USERELATIONSHIP`, or `TREATAS`.
- Never end a measure with `+ 0` (tables then cross-join). A measure in a boolean CALCULATE filter must go in a VAR first.
- Prefix DAX variables with an underscore (`VAR _asOf`); a name matching a DAX function or reserved word (MINA, DATE, STATUS, ID) fails at deploy.
- Each metric uses the date its requirement names: say so in its description and visual title, not the subtitle (120 chars).
- Never handle credentials; models bind to existing connections.
- Unmatched many-side keys add a blank row to the one side, so `VALUES`/`COUNTROWS` count one extra: use `DISTINCTCOUNT` of the key or exclude `ISBLANK`.
- A page filter is fixed; a slicer on the same column can only narrow it. For a default scope readers may widen, filter the scoped pages and add an unscoped page.
- Codes may share a label in `labels:` (and its sort position): group many codes into one business label.
- An empty visual the data explains is not a failure; say so, do not ship again. Cards show blank counts as 0.
- A grid with no measure and columns from several tables runs for minutes (`check` warns): add a measure.
- Verify cannot see rendering; give the user the URL.
