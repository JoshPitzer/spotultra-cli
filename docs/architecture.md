# Architecture

```
spotultra/
  cli.py              presentation only; imports workflows
  workflows/          use cases: session, discover, publish, verify, operate, edit, target (deployed-model resolution and readback), extract (.pbix to PBIP folders), summarize (summary.md per conversion)
  service/            Microsoft Entra auth, HTTP, Fabric items and definitions, Power BI datasets and imports; no spec knowledge
  core/
    project.py        spotultra.yaml, source resolution, {{placeholder}} filling
    library.py        reads data/library (sources, visuals, theme)
    model/            semantic types, model.yaml parsing and validation, TMDL writer, edit operations on a model.yaml dict, shape (deployed model rows to Model)
    report/           report.yaml: fields, layout, theme, visual factory, PBIR writer, visual-to-DAX
    discovery/        discovery models, profiling queries, join detection, profile rendering
    summary/          reads PBIP folders already loaded as text: TMDL syntax, model (tables, measures, relationships), report (PBIR and PBIR-Legacy), markdown summary
    specyaml.py       YAML loader keeping file:line:col marks and raw scalar text; collects spec errors
    checks.py dax.py pbip.py connections.py
  config.py           settings from data/config/settings.yaml, SPOTULTRA_CONFIG, env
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
| `core.checks` | errors, core.specyaml |
| `core.connections` | nothing |
| `core.library` | config, errors |
| `core.project` | errors, core.library |
| `core.model` | errors, core.dax, core.specyaml |
| `core.report` | errors, core.dax, core.model, core.specyaml |
| `core.discovery` | core.dax, core.model, core.project |
| `core.summary` | nothing |
| `service` | config, errors |
| `workflows` | config, errors, service, core.* |
| `cli` | errors, workflows |

`core.model` and `core.report` read no files outside their inputs and touch no network; library data is passed in by workflows.

Also enforced: no comments or docstrings in code, no IDs or service URLs in code.

## Extension by data

| To add | Edit |
|---|---|
| a data source connector, including how its models bind to connections | `spotultra/data/library/sources/<name>.yaml` (`connection: {type, path}`) |
| a report visual type | `spotultra/data/library/visuals.yaml` |
| colors, fonts, layout | `spotultra/data/library/theme.yaml` or `theme:` in report.yaml |
| which measures get a card zero-display companion, the grid cost thresholds `check` warns at, and the recency gap `discover` flags | `spotultra/data/library/rules.yaml` |
| app registration, cloud, token audiences | `spotultra/data/config/settings.yaml` or overrides |

`tests/test_extension.py` proves a new visual type, source template (including its connection binding format), setting and rule work with no code change. `config/settings.yaml` `connections.paths` remains only as a fallback for data source types no template declares.

## Built-in corrections

Two failures that cost earlier runs a ship cycle are now decided before deployment, from the specs alone. `core/model/declare.companions` adds a hidden companion measure (`VAR _v = [Base] RETURN IF(ISBLANK(_v), 0, _v)`, named by `rules.yaml` `card_zero.suffix`) for every visible measure whose outer function is a count (`card_zero.functions`), or whose outer value is another count measure, resolved transitively; `core/report/fields.Fields.card` binds a card to the companion, labeled with the base measure's name, and every other visual keeps the base measure's blank, so no measure is ever written with `COALESCE` or `+ 0`. `core/model/shape` recognizes the companion shape in a deployed model, so report projects on a SpotUltra-built model get the same binding. `core/report/cost.grid_warning` flags a `grid` visual with no measure whose columns reach `grid_cost.min_columns` from `grid_cost.min_tables` tables; `check` and `ship` return it as a warning, since `verify` saw such a visual take over 100 s.

`check`, `model build` and `deploy` report `measures` (authored) and `card_companions` apart.

## Discovery

One deployment and one refresh of a fixed-shape model, evaluated by the Power BI service: `_Tables` (the source's tables, from `list_m`), `_Schema` (native column types), `_Rows` (row counts), `_Values` (every cell as table, row, column, value), `_Times` (rows per hour of day for each datetime column, so the profile says whether a column carries a time and which hours), `_Pairs` (row-by-row equality of each pair of datetime columns in a table, which exposes a column documented as UTC that is in fact a copy of a local one) and optional `_Freshness`. Tables are read through the single `Source` expression, so the model has one data source, bound to an existing connection. DAX then profiles every column and tests join candidates. When `_Freshness` is present, one more DAX query takes the latest date value of every datetime column (`profile.recency_query`), and `profile.recency` sets each table's file write date against it; `profile.md` prints the table under Data recency and, when the gap exceeds `rules.yaml` `recency.gap_days`, says the as-of date is a requirement decision. Every run from _08 to _16 had re-derived that gap by hand. Output: `profile.md` and `.spotultra/discovery/profile.json`. The Discovery model holds nothing else: a `query` against it that fails says so and points at the profile or at the deployed model.

## Verification

A `source:` table's `columns` may carry `m:` (one Power Query expression over the declared columns), added after the typed columns in the generated M and cleaned to null on error unless `strict`; `spec` warns when a calculated column `expr` references only its own row, since that belongs in M.

`verify` probes every calculated column (a model.yaml column with `expr`) once with `COUNTROWS(FILTER(VALUES(column), TRUE()))`, so a column whose expression failed at refresh is reported in `column_errors` as `Table[Column]` with the engine's error text; it then evaluates every measure in the deployed model (`measure_errors`), compares `checks.yaml` (scalar `dax` checks batched twelve to a query; `column` + `in` lists values outside the set with counts, `column` + `between` compares MIN and MAX, `dax` + `by` evaluates one value per group and names the failing groups), and runs every built visual's fields as DAX with page and visual filters. When `ship`'s checks stage stops, the stop message names each calculated column error before the failed checks. It cannot see rendering.

## Report projects

A semantic model and the reports on it are authored apart. A model project holds model.yaml and checks.yaml; a report project holds report.yaml and a `model:` reference in spotultra.yaml (name, and `model_workspace` when the model is elsewhere). `workflows/target.py` resolves the referenced model and reads its shape with four `INFO.VIEW` DAX queries through the same executeQueries endpoint `verify` uses, which needs only Build permission and works for models SpotUltra did not build; `core/model/shape.py` turns those rows into the same `Model` type the report writer and `dictionary` already consume, so nothing downstream knows which loader ran. There is no cache and no interface file: `check` reads live. Report projects refuse every model command, ship the report bound to the referenced model (cross-workspace when needed), verify visuals only, and default the report name to the project name so sibling reports on one model do not collide.

## Extraction

`extract` turns `.pbix` files into the same `<Name>.Report` and `<Name>.SemanticModel` folders `model build` and `report build` write, one `<out>/<name>/` per file. `workflows/extract.py` plans every file first (hash, current, name collisions), then converts `--parallel` files at once: it publishes each through the Power BI imports API (`nameConflict=GenerateUniqueName`, so it never overwrites an existing item and deletes only the ids its own import returned; only a throttled upload is retried), reads the report and model definitions concurrently through Fabric `getDefinition` (TMDL; the report in the format the service stores it, since PBIR-Legacy reports cannot be converted by the API), writes the parts with `core/pbip.py` into a hidden staging folder and renames it into place, then deletes the published report and semantic model unless `--keep`. Long-running operations are polled from `http.poll_seconds` (default 1) growing by half each time up to the service's `Retry-After`, because definitions finish in seconds while the service hints 20. The report's `definition.pbir` is rebound `byPath` to the sibling model folder, because the published model it pointed at no longer exists. `<out>/mapping.json` maps each source path to its conversion folder, formats, counts, seconds, source hash and item ids; the main thread alone writes it, after each file. A rerun skips sources whose hash matches, refuses folders the mapping does not list, and a failed re-extraction keeps the previous conversion with `last_error`.

After converting, `extract` writes `<name>/summary.md` for every conversion and `<out>/index.md` (`summarize <out>` rewrites them offline). `core/summary` parses TMDL into a node tree (`tmdl.py`), reads tables, columns, measures, relationships, functions and roles from it (`model.py`), reads pages, visuals with their bound fields, filters, bookmarks and themes from PBIR or PBIR-Legacy (`report.py`), and renders markdown (`render.py`). It skips `cultures/` (Q&A linguistic metadata, about half the model text) and `StaticResources`, leaves out auto date/time tables, shortens string literals over 160 characters (embedded images), and cuts DAX after 30 lines and M after 12, naming the file that holds the rest. Summaries come to about 3% of the extracted text.

## Pipeline

One agent following the guide is the default way to build. `workflows/pipeline.py` defines the optional role pipeline (orchestrator, modeler, tester, report-builder): each phase names what the role reads, writes and the command that proves it done. The modeler reads the requirement and the documents and writes model.yaml, checks.yaml and the report brief itself, so no plan or brief is written only to be re-read; the tester and the report-builder run at the same time. The handoffs are files SpotUltra validates: `model.yaml` and `checks.yaml` (`check`), `brief/report-brief.yaml` (`brief check`, page measures against model.yaml), `dictionary.md` (`dictionary`, offline from model.yaml) and `remediation.json` (`workflows/remediation.py`, written by `ship`). An earlier six-role version (analyst, model-owner and builder handing over briefs and plans) tripled wall-clock and tokens for the same deliverable. Role instructions live in `spotultra/data/roles/<name>.md` and are printed by `role`. Ownership of a failure is computed from its kind and, for checks, from the check's `source`, so no role decides what is theirs.
