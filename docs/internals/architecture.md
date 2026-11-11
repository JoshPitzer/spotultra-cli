# Architecture

The module map, the import rules the tests enforce, what is extended by data, and the corrections built into the specs. What the catalog holds and how an agent works through it is in [the catalog](../catalog/README.md).

```
spotultra/
  cli.py              presentation only; imports commands
  commands/           one module per CLI command (use-case layer): session (project open, auth, run log), capabilities (what SpotUltra can do, read from the data/capabilities/ tree, one YAML file per level, and disclosed a level at a time), connect, discover, check, edit, publish (build and deploy), ship (stages and remediation.json), verify, evidence, operate (about, guide, workflow, init, sources, query, refresh), catalog (the catalog report, init and status), requirement (new, add, check), datasource (new, add, check), connection (add, probe, discover), report_template (list, new, set, default, check, preview), example (image workflow), example_choices (validation and proposals for reviewed navigation/slicer/figure/visual/control design), example_controls (staged control interpretation and ready child visual materialisation), example_figures (staged card interpretation and ready style materialisation), example_headers (complete header groups, native appearance and staged artwork), report_members (actual member queries for per-panel palette bindings), preview_content (immutable prebound visual selection and appearance application), visual_catalog (catalog inspection, validation and managed installation), example_layout (staged text-room resolution and freshness validation), example_slicers (separate staged slicer text/surfaces and ready native styles), example_visuals (staged chart/grid appearance and ready per-panel styles), manage (inspect, schedule, remove-model), dictionary (dictionary.md for report authoring), remediation (remediation.json from a ship result), state, target (deployed-model resolution and readback), extract (.pbix to PBIP folders), summarize (summary.md per conversion)
  service/            Microsoft Entra auth, HTTP, Fabric items and definitions, Power BI datasets and imports; capture/ renders one page of a deployed report off screen and saves its canvas, with one module per operating system (macos) behind `capture.page`, chosen by the `os` the catalog's scaffold.json records; no spec knowledge
  core/
    project.py        spotultra.yaml, source resolution, {{placeholder}} filling
    catalog.py        the SpotUltra catalog: scaffold.json marker, directory layout, catalog resolution
    storage.py        cross-process transaction locks, atomic file writes and recoverable directory publication
    extracted.py      extracted kinds shared by requirements and data sources: <kind>.yaml items checked, with positioned errors, into <kind>.json
    raw.py            raw items as received: stored by sha256, never modified, listed in a manifest; duplicates refused across the catalog
    requirement.py    a requirement in the catalog: raw items, extracted/<kind> yaml checked into json
    datasource.py     a data source the requirements name: data-source.json record, raw items, mapping.json entry
    connection.py     a tenant connection stored under data-sources/connections as reaching one data source
    design/           raster tooling for example report images: canvas framing, background estimation, the ruler and layer rendering; its internal hierarchy is detailed below
    naming.py         the naming convention for deployed items: the catalog's _settings/naming-conventions.yaml (written from data/settings/naming-conventions.yaml at catalog init), rendered over the project name
    library.py        reads data/library (source templates, probe)
    settings.py       a project's report template (theme, layout, power-bi-theme, styles, visuals, rules, assets) from the catalog that governs it, the one spotultra.yaml names or the default, validated on every read; set_values merges values into a template, validates the result and writes only what changed
    mcode.py          Power Query (M) generation shared by project, model and discovery
    model/            semantic types, model.yaml parsing and validation, TMDL writer, declare (companions), edit operations on a model.yaml dict, shape (deployed model rows to Model)
    report/           report.yaml: fields, layout (boxes and rows), regions (the template's layout.yaml: the page carved into regions, validated by name; the body's row count, heights and overflow policy), theme (slot filling for the template's power-bi-theme and styles), cost, visual factory (binds fields and places; formatting comes from the template's styles), PBIR writer (places a page's slicers, figures, strip and visuals into the regions, lays the body out by the template's words, cuts overflow into views or pages by its policy, and places the chrome from its word lists), controls (shared native control contract and binding validation), headers (header component validation and native rendering), palette (typed category/series colour selectors), visual-to-DAX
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
| `core.catalog` | config, errors, core.storage |
| `core.storage` | errors |
| `core.raw` | errors |
| `core.extracted` | errors, core.raw, core.specyaml |
| `core.datasource` | errors, core.catalog, core.raw, core.extracted |
| `core.connection` | errors, core.catalog, core.raw |
| `core.naming` | errors, core.catalog |
| `core.design` | errors |
| `core.visual_vocabulary` | errors, core.catalog |
| `core.settings` | errors, core.catalog, core.report |
| `core.requirement` | errors, core.catalog, core.specyaml, core.raw, core.datasource, core.extracted |
| `core.project` | errors, core.library, core.mcode |
| `core.model` | errors, core.dax, core.specyaml, core.mcode, core.storage |
| `core.report` | errors, core.dax, core.model, core.specyaml, core.storage |
| `core.discovery` | core.library, core.dax, core.model, core.project, core.mcode |
| `core.summary` | nothing |
| `service` | config, errors |
| `commands` | config, errors, service, core.* |
| `cli` | errors, commands |

`core.model` and `core.report` read no files outside their inputs and touch no network; library data is passed in by commands.

Visual authoring follows the same boundary. `core.catalog` reads the catalog's `visual-authoring/index.yaml` and indexed per-visual YAML files. The index supplies shared appearance slots; each visual supplies its named native slots, typed controls and palette capability. Commands expose those definitions and pass them to the report library. `core.report.authoring` validates literal named-slot values against those supplied definitions and lowers them to ordinary native objects and container properties; it reads no files, measures no images and creates no model bindings. The example command reads the catalog vocabulary, template modes and authoring definitions once per command through `core.visual_vocabulary`. Staging can inspect and promote images independently of the preview model and its bindings. The example command records those choices and compiled properties in the existing staged visual interpretation. `core.report.palette` validates and applies the supplied profile generically; native visual names, palette roles and property targets are data rather than Python maps. The prebound visual catalog supplies model references independently, and appearance overrides do not rewrite its query.

Also enforced: no comments or docstrings in code, no IDs or service URLs in code.


## Image-processing hierarchy

`core.design` is the tooling behind `spotultra example`. The client LLM decides what the report's header, navigation, figures, slicers, chart area and controls are by looking at the image; the package measures, crops, estimates the backing, records the regions the LLM chooses and renders each layer. Nothing here reads text or classifies content. Image geometry drives measurement scale; uncertain framing or backing is exposed for correction through built-in box, radius and surface choices.

| Responsibility | Modules |
|---|---|
| Basic values and geometry | `constants` names the raster workflow values, the layer names and the file names; `geometry` supplies pure span and connected-component operations |
| Colour | `shades` supplies colour parsing, dominant colours, distances and measured noise |
| Canvas | `framing` loads an image with its orientation and alpha normalised, finds the report canvas inside a frame or shadow, and cleans or mattes rounded corners |
| Backing | `margins` reconstructs the empty canvas from its margins and paints chosen flat colours and measured surfaces over it |
| Ruler | `measure` reports the frame, the runs of colour along a line, what a box holds (colours, content bounds, content share against the backing) and a zoomed crop |
| Backing | `backing` fits the backing of a box as one colour or one linear gradient from sampled pixels, ignoring content, for the ruler's `surface` measurement |
| Elements | `elements` finds the separate elements inside a layer's region, their position and size, measured against the canvas background or the panel colour just outside the region; how each looks (fill, outline, ink); and the parts inside an element, measured against its fill without its frame |
| Layers | `rendering` cuts regions onto a transparent full-size canvas, checks a saved layer against its recorded geometry and draws the staged text-layout overlay |

`tests/test_design_architecture.py` declares each module's permitted imports and checks that the actual and declared graphs are acyclic, that imports are static and that initialisers are empty. The command layer (`commands/example.py`) owns the workflow: targets, stage records, next-step texts, edits and warnings. `commands/example_choices.py` supplies pure candidate, proposal and validation operations for the client's explicit navigation states and per-element slicer, figure, visual and control designs. Navigation choices may use ruler-measured inner boxes inside an existing element; `example.py` measures these as parent-linked `design_samples` while retaining the outer navigator geometry. Proposals use measured geometry and appearance; they do not establish report semantics. The command also records optional client-selected ordered chart palettes through `--palette`, retaining provenance and invalidating choices after chart geometry/element edits. `commands/example_figures.py` validates the client's per-card interpretation of `canvas-figures.png` and measures panel/text colours to materialise ready native card styles during staging. The existing `stage.json` holds each card's design, saved `figure_styles` and a source fingerprint; review and promotion require current styles. Shape, value/label order, alignment, fonts and spacing are established there, and template generation copies these saved styles onto figure slots without reinterpreting the image. `commands/example_controls.py` validates the client's interpretation of `canvas-controls.png`, measures label/icon colours and materialises ready child control visuals during staging. The same stage record holds `design`, `control_visuals` and a source fingerprint; complete children and current visuals are required before review/promotion. `core.report.controls` defines the native control and action-binding contract. Intent and observed state do not invent hidden behavior: unbound references are shown faithfully in preview, while real report pages must resolve functional bindings. `commands/example_layout.py` resolves named text rooms during layer generation and validates saved geometry against its input fingerprint without recalculating it on read. The stage stores the rooms and a `canvas-text-layout.png` overlay before review; all captured layers can constrain those rooms. `commands/report_template.py` consumes those saved text boxes when translating a selected reviewed stage into template values, preserving each slicer's appearance and layout on its own slot, and `core.report` validates and renders those slot settings.

## Extension by data

| To add | Edit |
|---|---|
| a data source connector, including how its models bind to connections | `spotultra/data/library/sources/<name>.yaml` (`connection: {type, path}`) |
| a report visual type | `visuals.yaml` of the default report template in the catalog's `_settings/report-templates/<template-id>/`, named in `report-templates.json` (shipped: `spotultra/data/settings/report-templates/spotultra-default/`); in a catalog, through `spotultra report-template set` |
| a visual's named appearance slots, supported typed controls and native palette mapping | `_settings/visual-authoring/<native>.yaml`, indexed by `visual-authoring/index.yaml`; shared position/container slots belong in the index. `visual-catalog list --id <id> --slot <name>` exposes one slot to the authoring agent. These definitions contain capabilities, not model fields or chosen appearance values. |
| colors, fonts | `theme.yaml` of the report template (`spotultra report-template set <t> --value theme.<path>=<value>`), or the `theme:` override in spotultra.yaml or report.yaml |
| where the title, navigation, filters, figures, headline, banner and buttons sit, the order of the regions, a band behind a region, how filters and figures wrap, the canvas, grid, budgets and tooltip sizes | `layout.yaml` of the report template (`set <t> --value layout.<path>=<value>`), or `layout:` in the `theme:` override; `core/report/regions.py` validates it and carves the page, the writer places into the boxes |
| the company name, the logo and its width, a page background image | `brand` in `theme.yaml` and `canvas.background` in `layout.yaml`, naming files in the template's `assets/` folder (`spotultra report-template asset`); the writer registers each named file as a report resource and the `logo` and `company` items place them where the header or footer lists them |
| which Power BI theme property gets which colour, font or size | `power-bi-theme.yaml` of the report template: the Power BI theme as Power BI reads it, with `{{colors.ink}}`-style slots filled from `theme.yaml` and `layout.yaml` at build (`core/report/theme.fill`) |
| how a card, strip, text box, banner, slicer, button, trend, gradient, reference line or the page is formatted | `styles.yaml` of the report template: one section per kind the writer makes, in Power BI's `objects` nesting with the same slots; the writer wraps plain values into literals (`core/report/pbir.styled`) and adds only what it computes |
| which measures get a card zero-display companion, the grid cost thresholds `check` warns at, the recency gap `discover` flags, whether charts show data labels by default, the slicer words and their modes, the limits on views, strip figures and reference labels, the report behaviours (slicer sync, button and chart tooltip behaviour, the value gradient switch, report settings), the prior-year measure words, formats and points scale, the default date format, the model's own words, what the draft model.yaml says, and the slow-visual threshold | `rules.yaml` of the report template |
| the words on view, open and back buttons and the tooltip page name | `wording` in `styles.yaml` of the report template |
| Azure CLI settings, cloud endpoints and token audiences | `spotultra/data/config/settings.yaml` or overrides; the active tenant is the selected catalog's `scaffold.json.tenant_id` |
| what `spotultra example` tells the agent to do next with an example image, the steps it prints with `--steps`, and uncertainty guidance for design proposals | `spotultra/data/example/next.yaml`, `steps.md` and `design.yaml`; the design helper returns keys whose guidance the command resolves from data |
| a thing to extract from an example image, tracked in every example's stage.json | `spotultra/data/example/targets.yaml`: the image name, producing step and layer name. A parent layer lists the child layers cut out of its image under `cutouts` |
| a command's `--help` text and its place in the guide's command reference | `spotultra/data/help/commands/<name>.yaml`; shared option help in `spotultra/data/help/spotultra.yaml` |
| how deployed items are named | `_settings/naming-conventions.yaml` in the catalog (shipped default: `spotultra/data/settings/naming-conventions.yaml`) |

`tests/test_extension.py` proves a new visual type, source template (including its connection binding format), setting and rule work with no code change. `config/settings.yaml` `connections.paths` remains only as a fallback for data source types no template declares.

## Built-in corrections

The `core.report.text_metrics` module estimates native textbox line height and text wrapping. The stage resolver uses the reviewed point size and clear space around the measured glyphs to fit a line. The report writer also checks the replacement text after applying case and spacing. Power BI uses the browser’s font metrics. These estimates can be verified against the rendered preview.

Two defects are decided before deployment, from the specs alone. `core/model/declare.companions` adds a hidden companion measure (`VAR _v = [Base] RETURN IF(ISBLANK(_v), 0, _v)`, named by `rules.yaml` `card_zero.suffix`) for every visible measure whose outer function is a count (`card_zero.functions`), or whose outer value is another count measure, resolved transitively; `core/report/fields.Fields.card` binds a card to the companion, labeled with the base measure's name, and every other visual keeps the base measure's blank, so no measure is ever written with `COALESCE` or `+ 0`. `core/model/shape` recognizes the companion shape in a deployed model, so report projects on a SpotUltra-built model get the same binding. `core/report/cost.grid_warning` flags a `grid` visual with no measure whose columns reach `grid_cost.min_columns` from `grid_cost.min_tables` tables; `check` and `ship` return it as a warning.

`check`, `model build` and `deploy` report `measures` (authored) and `card_companions` apart.

## Report projects

A semantic model and the reports on it are authored apart. A model project holds model.yaml and checks.yaml; a report project holds report.yaml and a `model:` reference in spotultra.yaml (name, and `model_workspace` when the model is elsewhere). The separation is enforced: `project.load` refuses report.yaml in any model project, a model project's `ship` ends with the `init --requirement ... --model` command that creates the report project, `guide -p` prints the whole guide until `discover` has written model.yaml (a builder given only the project folder otherwise never sees the workflow) and moves to the `report-project` step once the model is shipped, and `spotultra catalog` proposes the report project (`no_report_project`, with the model name read from the model project's state) and hands its build to a subagent with `data/catalog/brief-report.md`. `init --requirement ... --model` records `model_project`, the semantic-model project that deploys that model. `commands/target.py` resolves the referenced model and reads its shape with four `INFO.VIEW` DAX queries through the same executeQueries endpoint `verify` uses, which needs only Build permission and works for models SpotUltra did not build; `core/model/shape.py` turns those rows into the same `Model` type the report writer and `dictionary` already consume, so nothing downstream knows which loader ran. There is no cache and no interface file: `check` reads live. Report projects refuse every model command, ship the report bound to the referenced model (cross-workspace when needed), verify visuals only, and take the report's name from the catalog's naming convention over the project name, so sibling reports on one model do not collide.


`commands/example_slicers.py` validates separate slicer header/value glyph samples, input/outer surfaces, typography, mode and observed field type. Staging materialises current `slicer_styles` and a fingerprint from the published layer pixels. `commands/example_visuals.py` does the same for chart/grid panels, including text visibility, surfaces, chart marks and grid formatting. Read/review/promotion validate saved styles without remeasuring pixels. `report_template` copies ready payloads to `Slot.slicer` and `Slot.visual`; native rendering applies them after defaults. Preview chooses compatible source families and actual model field types, and real range slicers reject text fields rather than rely on service fallback.

`commands.example_navigation` validates reviewed item bounds and label/icon evidence, measures aligned row and column candidates, and stages the neutral backing, active decoration and two state illustrations. `core.report.navigation` validates the promoted navigation slots and builds page-linked buttons using their live page names and selected state.

Header groups are completely interpreted in staging by `commands.example_headers`; named page title/subtitle remain independent. Staged image assets carry hashes, and unresolved dynamic content keeps intent separate from measure binding. `core.report.headers` renders native shapes/text/images and refuses missing actual bindings. There is no successful anonymous-header fallback. Exact visual identity, panel palette and scoped grid-column effects are saved by `commands.example_visuals`; promotion only copies these definitions. `core.report.palette` emits typed member/measure selectors, while `commands.report_members` resolves actual values from the bound model through the public service facade for preview/build/check. Core rendering has no service imports.

Preview invariant: one shared synthetic model plus a predefined, model-bound visual catalog plus the selected template's appearance produce the report. `commands.preview_content.Catalog` validates the library as a whole, caches its fixed field references and selects immutable definitions. `report_template.composed` assembles those entries; it never infers or constructs new business bindings from an image. Field-role aliases may be translated while literal bound fields remain unchanged. `visual_catalog` provides catalog-only inspection/checking and an explicit managed installer; package data is used for installation only, never as a runtime fallback. Runtime styling uses cloned definitions and cloned layout settings.

Native formatting support is defined once in `core.report.theme.visual_options` and `visual_effect_problems`. Staging, template validation, report guidance and native generation use those same decisions. Native tableEx and pivotTable support heatmaps and data bars independently of incomplete option lists in existing template data. Heatmaps bind separately to numeric Values fields, preserving text/date columns and grid typography. The focused pipeline contract test sweeps registered visual kinds and supported effect combinations from generic staged designs through shared-model composition and native output.
