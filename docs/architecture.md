# Architecture

```
spotultra/
  cli.py              presentation only; imports commands
  commands/           one module per CLI command (use-case layer): session (project open, auth, run log), connect, discover, check, edit, publish (build and deploy), ship (stages and remediation.json), verify, evidence, operate (guide, init, sources, query, refresh), catalog (catalog init and status), requirement (new, add, check), datasource (new, add, check), connection (add), manage (inspect, schedule, remove-model), dictionary (dictionary.md for report authoring), remediation (remediation.json from a ship result), state, target (deployed-model resolution and readback), extract (.pbix to PBIP folders), summarize (summary.md per conversion)
  service/            Microsoft Entra auth, HTTP, Fabric items and definitions, Power BI datasets and imports; no spec knowledge
  core/
    project.py        spotultra.yaml, source resolution, {{placeholder}} filling
    catalog.py        the SpotUltra catalog: scaffold.json marker, directory layout, catalog resolution
    extracted.py      extracted kinds shared by requirements and data sources: <kind>.yaml items checked, with positioned errors, into <kind>.json
    raw.py            raw items as received: stored by sha256, never modified, listed in a manifest; duplicates refused across the catalog
    requirement.py    a requirement in the catalog: raw items, extracted/<kind> yaml checked into json
    datasource.py     a data source the requirements name: data-source.json record, raw items, mapping.json entry
    connection.py     a tenant connection stored under data-sources/connections as reaching one data source
    naming.py         the naming convention for deployed items: the catalog's _settings/naming-conventions.yaml (written from data/settings/naming-conventions.yaml at catalog init), rendered over the project name
    library.py        reads data/library (source templates, probe)
    settings.py       a project's report template (theme, visuals, rules) from the catalog that governs it
    mcode.py          Power Query (M) generation shared by project, model and discovery
    model/            semantic types, model.yaml parsing and validation, TMDL writer, declare (companions), edit operations on a model.yaml dict, shape (deployed model rows to Model)
    report/           report.yaml: fields, layout, theme, cost, visual factory, PBIR writer, visual-to-DAX
    discovery/        discovery models, profiling queries, join detection, type hints, draft model.yaml, profile rendering
    summary/          reads PBIP folders already loaded as text: TMDL syntax, model (tables, measures, relationships), report (PBIR and PBIR-Legacy), markdown summary
    specyaml.py       YAML loader keeping file:line:col marks and raw scalar text; collects spec errors
    checks.py dax.py pbip.py connections.py
  config.py           settings from data/config/settings.yaml, SPOTULTRA_CONFIG, env
  help.py             CLI help text from data/help (one file per command)
  commands/catalog.py `spotultra catalog`: first-run steps from data/catalog/steps.md, the current state, the next step from data/catalog/next.yaml and the build subagent's brief from data/catalog/brief.md; `catalog init` and `catalog status`
  errors.py           SpotUltraError hierarchy
```

## Modularity rules (enforced by tests/test_architecture.py)

| Unit | May import |
|---|---|
| `errors` | nothing |
| `config` | errors |
| `core.dax` | errors |
| `core.pbip` | nothing |
| `core.specyaml` | errors |
| `core.mcode` | errors |
| `core.checks` | errors, core.specyaml, core.dax |
| `core.connections` | nothing |
| `core.library` | config, errors |
| `core.catalog` | config, errors |
| `core.raw` | errors |
| `core.extracted` | errors, core.raw, core.specyaml |
| `core.datasource` | errors, core.catalog, core.raw, core.extracted |
| `core.connection` | errors, core.catalog, core.raw |
| `core.naming` | errors, core.catalog |
| `core.settings` | core.catalog |
| `core.requirement` | errors, core.catalog, core.specyaml, core.raw, core.datasource, core.extracted |
| `core.project` | errors, core.library, core.mcode |
| `core.model` | errors, core.dax, core.specyaml, core.mcode |
| `core.report` | errors, core.dax, core.model, core.specyaml |
| `core.discovery` | core.dax, core.model, core.project, core.mcode |
| `core.summary` | nothing |
| `service` | config, errors |
| `commands` | config, errors, service, core.* |
| `cli` | errors, commands |

`core.model` and `core.report` read no files outside their inputs and touch no network; library data is passed in by commands.

Also enforced: no comments or docstrings in code, no IDs or service URLs in code.

## Extension by data

| To add | Edit |
|---|---|
| a data source connector, including how its models bind to connections | `spotultra/data/library/sources/<name>.yaml` (`connection: {type, path}`) |
| a report visual type | `visuals.yaml` of the report template in the catalog's `_settings/report-templates/<name>/` (shipped default: `spotultra/data/settings/report-templates/default/`) |
| colors, fonts, layout | `theme.yaml` of the report template, or `theme:` in report.yaml |
| which measures get a card zero-display companion, the grid cost thresholds `check` warns at, and the recency gap `discover` flags | `rules.yaml` of the report template |
| app registration, cloud, token audiences | `spotultra/data/config/settings.yaml` or overrides |
| a command's `--help` text and its place in the guide's command reference | `spotultra/data/help/commands/<name>.yaml`; shared option help in `spotultra/data/help/spotultra.yaml` |
| how deployed items are named | `_settings/naming-conventions.yaml` in the catalog (shipped default: `spotultra/data/settings/naming-conventions.yaml`) |

`tests/test_extension.py` proves a new visual type, source template (including its connection binding format), setting and rule work with no code change. `config/settings.yaml` `connections.paths` remains only as a fallback for data source types no template declares.

## Built-in corrections

Two failures that cost earlier runs a ship cycle are now decided before deployment, from the specs alone. `core/model/declare.companions` adds a hidden companion measure (`VAR _v = [Base] RETURN IF(ISBLANK(_v), 0, _v)`, named by `rules.yaml` `card_zero.suffix`) for every visible measure whose outer function is a count (`card_zero.functions`), or whose outer value is another count measure, resolved transitively; `core/report/fields.Fields.card` binds a card to the companion, labeled with the base measure's name, and every other visual keeps the base measure's blank, so no measure is ever written with `COALESCE` or `+ 0`. `core/model/shape` recognizes the companion shape in a deployed model, so report projects on a SpotUltra-built model get the same binding. `core/report/cost.grid_warning` flags a `grid` visual with no measure whose columns reach `grid_cost.min_columns` from `grid_cost.min_tables` tables; `check` and `ship` return it as a warning, since `verify` saw such a visual take over 100 s.

`check`, `model build` and `deploy` report `measures` (authored) and `card_companions` apart.

## Discovery

One deployment and one refresh of a fixed-shape model, evaluated by the Power BI service: `_Tables` (the source's tables, from `list_m`), `_Schema` (native column types), `_Rows` (row counts), `_Values` (every cell as table, row, column, value), `_Times` (rows per hour of day for each datetime column, so the profile says whether a column carries a time and which hours), `_Pairs` (row-by-row equality of each pair of datetime columns in a table, which exposes a column documented as UTC that is in fact a copy of a local one) and optional `_Freshness`. Tables are read through the single `Source` expression, so the model has one data source, bound to an existing connection. DAX then profiles every column and tests join candidates. When `_Freshness` is present, one more DAX query takes the latest date value of every datetime column (`profile.recency_query`), and `profile.recency` sets each table's file write date against it; `profile.md` prints the table under Data recency and, when the gap exceeds `rules.yaml` `recency.gap_days`, says the as-of date is a requirement decision. Every run from _08 to _16 had re-derived that gap by hand. Output: `profile.md` and `.spotultra/discovery/profile.json`. `connection probe` comes first: one generic Power Query walker (`data/library/probe.yaml`) applied to the connector's `Source` lists what the connection can see, navigation tables and file listings alike, so nothing is written per connector; its result picks the template by format and is kept under the connection. `connection discover` then runs the same discovery with the stored connection's folder as the project, so the profile of what a connection can access lives in the catalog once, under the connection, before any project exists; the Discovery model is deleted from the workspace once profiled and its TMDL definition is kept under the connection, so the profile can be refreshed by running the command again. A project's `discover` reuses that profile when the project's `data_sources` lead to a connection profiled with the same template and parameters, and writes the project's `profile.md` and draft from the saved `profile.json` without deploying a second Discovery model. The Discovery model holds nothing else: a `query` against it that fails says so and points at the profile or at the deployed model.

## Verification

A `source:` table's `columns` may carry `m:` (one Power Query expression over the declared columns), added after the typed columns in the generated M and cleaned to null on error unless `strict`; `spec` warns when a calculated column `expr` references only its own row, since that belongs in M.

`verify` probes every calculated column (a model.yaml column with `expr`) once with `COUNTROWS(FILTER(VALUES(column), TRUE()))`, so a column whose expression failed at refresh is reported in `column_errors` as `Table[Column]` with the engine's error text; it then evaluates every measure in the deployed model (`measure_errors`), compares `checks.yaml` (scalar `dax` checks batched twelve to a query; `column` + `in` lists values outside the set with counts, `column` + `between` compares MIN and MAX, `dax` + `by` evaluates one value per group and names the failing groups), and runs every built visual's fields as DAX with page and visual filters. When `ship`'s checks stage stops, the stop message names each calculated column error before the failed checks. It cannot see rendering.

## Report projects

A semantic model and the reports on it are authored apart. A model project holds model.yaml and checks.yaml; a report project holds report.yaml and a `model:` reference in spotultra.yaml (name, and `model_workspace` when the model is elsewhere). The separation is enforced: `project.load` refuses report.yaml in any model project, a model project's `ship` ends with the `init --requirement ... --model` command that creates the report project, `guide -p` prints the whole guide until `discover` has written model.yaml (a builder given only the project folder otherwise never sees the workflow) and moves to the `report-project` step once the model is shipped, and `spotultra catalog` proposes the report project (`no_report_project`, with the model name read from the model project's state) and hands its build to a subagent with `data/catalog/brief-report.md`. `init --requirement ... --model` records `model_project`, the semantic-model project that deploys that model. `commands/target.py` resolves the referenced model and reads its shape with four `INFO.VIEW` DAX queries through the same executeQueries endpoint `verify` uses, which needs only Build permission and works for models SpotUltra did not build; `core/model/shape.py` turns those rows into the same `Model` type the report writer and `dictionary` already consume, so nothing downstream knows which loader ran. There is no cache and no interface file: `check` reads live. Report projects refuse every model command, ship the report bound to the referenced model (cross-workspace when needed), verify visuals only, and default the report name to the project name so sibling reports on one model do not collide.

## Extraction

`extract` turns `.pbix` files into the same `<Name>.Report` and `<Name>.SemanticModel` folders `model build` and `report build` write, one `<out>/<name>/` per file. `commands/extract.py` plans every file first (hash, current, name collisions), then converts `--parallel` files at once: it publishes each through the Power BI imports API (`nameConflict=GenerateUniqueName`, so it never overwrites an existing item and deletes only the ids its own import returned; only a throttled upload is retried), reads the report and model definitions concurrently through Fabric `getDefinition` (TMDL; the report in the format the service stores it, since PBIR-Legacy reports cannot be converted by the API), writes the parts with `core/pbip.py` into a hidden staging folder and renames it into place, then deletes the published report and semantic model unless `--keep`. Long-running operations are polled from `http.poll_seconds` (default 1) growing by half each time up to the service's `Retry-After`, because definitions finish in seconds while the service hints 20. The report's `definition.pbir` is rebound `byPath` to the sibling model folder, because the published model it pointed at no longer exists. `<out>/mapping.json` maps each source path to its conversion folder, formats, counts, seconds, source hash and item ids; the main thread alone writes it, after each file. A rerun skips sources whose hash matches, refuses folders the mapping does not list, and a failed re-extraction keeps the previous conversion with `last_error`.

After converting, `extract` writes `<name>/summary.md` for every conversion and `<out>/index.md` (`summarize <out>` rewrites them offline). `core/summary` parses TMDL into a node tree (`tmdl.py`), reads tables, columns, measures, relationships, functions and roles from it (`model.py`), reads pages, visuals with their bound fields, filters, bookmarks and themes from PBIR or PBIR-Legacy (`report.py`), and renders markdown (`render.py`). It skips `cultures/` (Q&A linguistic metadata, about half the model text) and `StaticResources`, leaves out auto date/time tables, shortens string literals over 160 characters (embedded images), and cuts DAX after 30 lines and M after 12, naming the file that holds the rest. Summaries come to about 3% of the extracted text.

## Catalog

Two agents share the work. The orchestrating agent, the client LLM the user talks to, runs `spotultra catalog`, keeps the catalog, processes the requirement and the source documentation, creates the project with `init`, and then hands the build to a fresh subagent with only the brief `catalog` prints: the project folder, the requirement's and sources' `extracted/` folders, and the CLI. The build subagent reads the guide and builds; its context never includes the orchestrator's conversation, which is what keeps a build's token cost flat. A SpotUltra catalog is a directory created once with `catalog init`. It is created as `spotultra-catalog` inside the location the user chooses, so it sits alongside whatever else is there; only that new directory must be empty. The location is the user's decision and the CLI is built so an agent cannot quietly make it: a location is accepted only with `--chosen-by-user`, an explicit assertion that it is the user's answer (with none, `catalog init` prompts on an interactive terminal and refuses otherwise); and the help text, `catalog` and every refusal tell the agent to ask the user, never to choose a location or pass one the user did not give. `scaffold.json` at the catalog's root marks it and records the scaffold version, creation time and tenant; nothing else is catalog-wide, because workspace and workflow are properties of a project and live in its `spotultra.yaml`. `_settings/` at the catalog root holds every default the user may change. `spotultra/data/settings/` in the package is its image: `catalog init` copies that tree file for file (`core/catalog.write_settings`), so adding a default is adding a file there, and at run time SpotUltra reads the catalog's copy only (a missing file is an error, never a fallback). `report-templates/default/` holds the theme, the visual vocabulary and the authoring rules that `check`, `report build`, `ship`, `discover` and the guide's visual list read through `core/settings.py`; a project outside any catalog is refused. `_settings/naming-conventions.yaml` is the naming convention: `catalog init` copies the shipped default (`{name} Semantic Model`, `{name} Report`, `{name} Discovery`, `{name} Probe`), `core/naming.py` resolves the governing catalog for a project (under its `projects/` tree, or naming a requirement) and renders the pattern over the project name, `discover` writes the model name into the draft, a report project's report takes its name from it, `init` checks the workspace for those names, and `check` refuses a model.yaml or report.yaml whose name departs from it; a project outside a catalog is refused, so there is no second source of names or settings. `inventory.json` lists what SpotUltra has deployed from the catalog: `commands/state.record`, which every deploy and refresh passes through, upserts one entry per project, item type and name (project path relative to the catalog, requirement, workspace and item ids, deploy and refresh times) whenever the project sits under the catalog's `projects/` tree or names a requirement, so connection probes and discoveries stay out; `remove-model` drops the entry with the item, and `spotultra catalog` prints the list under `deployed`. Every folder under the catalog is named by a GUID; friendly names are held inside files only.

`data-sources/` separates the data source from the ways of reaching it: `<data-source-id>/` holds one data source (`data-source.json`, its `raw/` knowledge as received, `extracted/`), `connections/<connection-id>/` holds each Power BI connection (named by its connection id) with `connection.json` and the `profile.md` for the data as it is through it, and `mapping.json` maps each data source id to the one or many connection ids that reach it. `requirements/<requirement-id>/` holds the requirement as received, its `feedback/` rounds, and `projects.json` listing the project ids built from it. `projects/` splits into `semantic-models/<project-id>/` (spotultra.yaml, model.yaml, checks.yaml) and `interactive-reports/<project-id>/` (spotultra.yaml, report.yaml); a model project's spotultra.yaml names its requirement, data source and connection by id, and a report project's names its requirement and the semantic model project by id.

`core/catalog.py` creates the tree and writes the catalog's README from the shipped `data/scaffold/catalog.md` (also printed by `spotultra catalog` and `spotultra about`), resolves a catalog (explicit path, `SPOTULTRA_CATALOG`, then walking up from the current directory a `scaffold.json` in the directory itself or in a `spotultra-catalog` beside it, then the catalogs remembered in `auth.home/catalog.json`) and reports its status. The pointer file keeps every catalog `catalog init` created, newest first; resolution takes the newest that still exists, `status` lists the others and the ones that are gone, and the refusal when none exists names the remembered paths that no longer exist. Project commands resolve the catalog the same way: `init --requirement` to place and register the project, `discover` to reuse a connection's profile, and `state.record` to keep the inventory.

## Requirements

A requirement is what the business needs, in the business's terms; what gets designed from it belongs to projects. `requirement new` creates `requirements/<requirement-id>/` with `raw/`, `extracted/`, `projects.json` (the project ids `init --requirement` registers, by kind) and `feedback/`. `raw/` holds what was received and is never modified: `requirement add --file` copies a document in as `<sha256>.<ext>`, `--text` stores the user's own words as `<sha256>.transcript.md`, and `raw/manifest.json` records each item's sha256, file, kind, name, time added and origin. The hash is of the content, so the same document handed over twice is refused whatever its filename, and a requirement stated over many prompts becomes many dated transcript items. A correction is a new raw item, never an edit. `extracted/` holds nine kinds, each a directory: overview, objectives, stakeholders, questions, definitions, rules, constraints, sources, acceptance. Raw items arrive in any form (a document, a ticket export, an email, a PDF, the user's words), so nothing is read from them mechanically; the extraction is the one structure the rest of SpotUltra works from. `overview` items carry `field`: `name` is the one-line name the deliverable will be called, which `init --requirement` gives the project (and refuses to invent when it is missing), `summary` is the executive summary, and any other field is a high-level fact that fits no other kind; `check` requires `field` on overview items, allows `name` and `summary` once each and keeps `field` off every other kind. The agent writes `<kind>.yaml` (one or more yaml files per kind), a list of items each with a unique `id`, a `text` and `sources` citing the raw sha256 values it came from; `requirement check` validates them with `file:line:col` errors and writes `<kind>.json`, one entry per item with kind and provenance, the mechanical view the rest of the catalog links to. `core/requirement.py` holds the requirement; `core/raw.py` holds the raw mechanics it shares with data sources; `core.specyaml` gives positioned yaml errors. A `sources` item may carry `data_source`, the id of a registered data source, which `check` verifies exists.

## Data sources

A data source is the thing a requirement needs data from: a relational database, files, an api, static or streaming data. It is one system however many connections reach it, so what is known about it is kept once. `data-source new --name --kind` registers it: a GUID folder under `data-sources/` with `data-source.json` (name, aliases, kind, what it is the system of record for), an empty `raw/` with its manifest, an empty `extracted/`, and an entry in `mapping.json` with no connections yet. `data-source add` takes the id, name or an alias, so a document lands on the source the user named; an unknown name is refused and lists the known sources, because a new source is a deliberate `new`, never a side effect of a typo. Content is stored once in the whole catalog: `add` on either a data source or a requirement refuses a sha256 already held anywhere, naming where. What a developer needs to know about a source is extracted into eight kinds under `extracted/`: entities, attributes, relationships, codes, temporal, metrics, controls, operations. Items follow the requirement item shape (unique `id`, `text`, `sources` citing raw hashes) plus an optional `object`, the table or column as the source names it; `data-source check` validates and writes `<kind>.json`. `core/extracted.py` holds the kinds mechanics both requirements and data sources use. Connections stay in `data-sources/connections/` and are tied to a source only through `mapping.json`. `core/datasource.py` holds this.

`connection add <connection-id> --data-source <ref>` is how a connection enters the catalog: the tenant's connection list (the same Fabric call `spotultra connections` uses) is read, the named connection is stored verbatim under `data-sources/connections/<id>/connection.json` with the data source id, tenant and observation time, and its id is appended to that data source's `connections` in `mapping.json`. A connection reaches one data source, so an id already mapped elsewhere is refused. The record keeps the service's own field names, including `connectionDetails.type` and `.path`, because `ship` matches bindings on exactly those values; `core/connection.py` holds this and keeps a derived listing of id, name, type, path and data source.
