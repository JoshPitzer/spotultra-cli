# Architecture

The module map, the import rules the tests enforce, what is extended by data, and the corrections built into the specs. What the catalog holds and how an agent works through it is in [the catalog](../catalog/README.md).

```
spotultra/
  cli/                the command line and nothing else: app (parse, dispatch, exit codes, the run log), parser (the root parser and the builder a command registers its arguments with), registry (the command modules under their capability category), reference (the guide's command reference), render (output). It knows no command's arguments
  commands/           the use-case layer, one package per capability category of data/capabilities/ and nothing loose beside them. A command module owns its arguments (`register`) and its handler (`invoke`)
    shared/           what the categories build on: session, state (each item kind's GUIDs and digests), target (the model a command works on, and the tenant work of one command invocation: rounds, the bound model's label and shape), connect (a model's connection plan and its binding step), workspaces (a workspace resolved by name, or created with the user's yes), publish, report_members (actual member queries for per-panel palette bindings)
      session/        a project and the run of a command, as a package with a declared import graph: vocabulary (the exchange's texts, names and option flags), project_records (a project's catalog folder and project.json), inputs (the param and source-file options), opening (project open by its GUID and catalog folder), authorization, command_run (the run of a command), output (progress lines), run_log, run_ids (the ids a result names)
      publish/        load, build, and the deploy, bind and refresh steps, as a package with a declared import graph: navigation (a model's source and how a table navigates it), loading (model.yaml loaded, parsed and named), member_palette (member queries for palette bindings), building (the model and the report built), deploying (the deploy decision, its ask and its record), removal (the delete ask), refreshing (the refresh ask, its outcome and its record), bind_refresh (the bind and refresh steps), deployment (the model, the report and the whole deploy), planning (the deployed model's connection plan), replacing (the replace option read), invocation (a project command's project and tenant work)
    setup/            about, capabilities (what SpotUltra can do, read from the data/capabilities/ tree, one YAML file per level, and disclosed a level at a time), catalog (the catalog report, init and status)
    requirements/     requirement (new, add, check), datasource (new, add, check)
    sources/          connection, connections, workspaces (a read-only lookup of a workspace by name), sources, profile_source (`profile-source`: the catalog's profiling source files listed, checked and recorded as proven), discover
      connection/     the `connection` command as a package with a declared import graph: command (its arguments, the action chosen, and add), probing (probe), discovering (discover), summaries (the stored connections listed), context (the workspace, names and source a probe or discovery takes), tenant_work (a connection's tenant work), messages
    develop/          init (command; sources, which resolves each source from given (the --template, --source-file and --param qualifiers) and profiles (names, saved profiles and connection entries from the catalog)), guide, workflow, model, report, deploy, check, edit, ship (stages and remediation.json), remediation (remediation.json from a ship result), verify, evidence, dictionary (dictionary.md for report authoring)
    design/
      example/        the image workflow as a package with a declared import graph, detailed below
      templates/      command (`report-template` and its compare), report_template (the actions: list, new, set, default, check, logo, asset), assignments (the values `set` takes), from_example (a reviewed stage carried into a template's layout, styles and assets), colours (palette-following tints and contrast), preview_compare, comparison_context, comparison_evidence
        library/      the catalog's shared visual library: terms (kinds, modes, field types), validation (each entry checked against the model), catalog (the validated library and its accessors), selection (the visual, figure or slicer a slot takes), references (a preview report's catalog references resolved), appearance (a slot's style laid over its definition), loading (the library read from a catalog)
        preview/      the template preview: assembly (the template as the writer's library, the composed pages, the gallery), deploy (build, then the steps that deploy and refresh it in the user's workspace), stored (what the preview deployed, per tenant)
      visuals/        visual_catalog (`visual-catalog`: inspection, validation, managed installation and the gallery preview)
    operate/          query, remove_model, remove_project
  exchange/           how a command has the Spotultra MCP do tenant work: runs (the run record, the steps and rounds, sending and following each step, resuming a run that was cut off, decisions taken once), client (the MCP client that calls the spotultra/cli tools over Streamable HTTP), endpoint (the running MCP processes' endpoint files), requests (the digests of requests and payloads, the run_queries request), instructions (the needs_user instruction and the refusals, from data/exchange/instructions.yaml), outcomes (a reply and the answers it carries), layout (the names and locations of the endpoint files, the work folder and the answers, from data/exchange/)
  core/
    project.py        spotultra.yaml, source resolution, {{placeholder}} filling
    catalog/          the SpotUltra catalog as a package: layout (the names of its folders and files), roots (the scaffold.json marker, finding and resolving a catalog), pointer (the remembered catalog), install (what `catalog init` writes), packaged (the shipped settings), records and templates (the report-template index, locking, publishing), content (a template's files, assets and visual authoring), logos, examples, naming, inventory, mapping
    profiling/        the catalog's profiling source files as a package: names (the rules, keys and messages from data), files (the manifests and source files of profiling/user and profiling/shipped), paths (dotted and wildcard paths into a file), resolve (a file through its extends chain, user/ before shipped/), entries (the entries of both manifests, and the one for a connection type, user winning), render (a file's questions filled for a made-up table from its style's placeholders in data/catalog/profiling.yaml, which name only keys of that style's structure, and from the run settings declared there with made-up values; a placeholder nothing fills is a problem), validate (a file and a manifest entry held to the required structure, each problem by file and path), record (a user entry recorded as proven)
    kit/              the profiling kit's route, as a package: names (route.yaml, notebook.yaml and messages), notebook (the notebook's ipynb from its cells and data), request (a pass's request, its files and run ids), reach (the read address or shortcut target from a connection's path and its manifest entry), result (the kit's result mapped onto the profile, the plan lines and the formats found)
    storage.py        cross-process transaction locks, atomic file writes and recoverable directory publication
    raw.py            raw items as received: stored by sha256, never modified, listed in a manifest; duplicates refused across the catalog
    requirement.py    a requirement in the catalog: requirement.json (its name and data sources), raw items, projects.json
    datasource.py     a data source the requirements name: data-source.json record, raw items, mapping.json entry
    connection.py     a tenant connection stored under data-sources/connections as reaching one data source
    design/           raster tooling for example report images: canvas framing, background estimation, the ruler and layer rendering; its internal hierarchy is detailed below
    naming.py         the naming convention for deployed items: the catalog's _settings/naming-conventions.yaml (written from data/settings/naming-conventions.yaml at catalog init), rendered over the project name
    library.py        reads data/library (source templates, probe)
    check_rules.py    the rules `check` holds authored files to: each `check` message's upfront statement (the `rules:` section beside it in its messages file, scoped by data/check-rules.yaml), rendered with the template values `check` reads: the model list by `discover`, the report list by `dictionary`, the checks list by `guide hardening`, and each by `guide <section> --rules`; `uncovered` and `stale` keep every message stated or marked with the reason it needs none
    settings.py       a project's report template (theme, layout, power-bi-theme, styles, visuals, rules, assets) from the catalog that governs it, the one spotultra.yaml names or the default, validated on every read; set_values merges values into a template, validates the result and writes only what changed
    mcode.py          Power Query (M) generation shared by project, model and discovery, and the names an M expression reads from outside itself (`references`)
    model/            semantic types, spec (model.yaml loaded and parsed) over parsing/ (terms, table_spec, column_spec, member_spec, model_checks, policy_spec, storage_checks: the storage modes and calculated tables Direct Lake allows beside each other), TMDL writer, policy (a table's refresh policy: its TMDL properties, the RangeStart and RangeEnd parameters and the compatibility features it uses), declare (companions), edit (the operations on a model.yaml dict, applied) over editing/ (lookup, references, renames, changes, relationships, yaml_text), shape (deployed model rows to Model)
    report/           report.yaml: fields, layout (boxes and rows), regions (the template's layout.yaml: the page carved into regions, validated by name; the body's row count, heights and overflow policy), theme (slot filling for the template's power-bi-theme and styles), cost, the visual factory (binds fields and places; formatting comes from the template's styles), the page writer (places a page's slicers, figures, strip and visuals into the regions, lays the body out by the template's words, cuts overflow into views or pages by its policy, and places the chrome from its word lists), controls (shared native control contract and binding validation), headers (header component validation and native rendering), palette (typed category/series colour selectors), visual-to-DAX
      template/       the checks a report template must pass: validation (the whole template), files (theme, visuals, assets, background), rules, styles, slot_data and slot_content (what each slot role may hold), text_runs, options (the native formatting a visual supports), objects, scalars
      visuals/        the visual factory as one class composed in `factory`, from `base` (rules, styles, containers) and the kinds it makes: `chrome`, `slicers`, `cards`, `controls`, `data` (data visuals), `styling` (a data visual's native style)
      page/           the page writer as one class composed in `page_writer`, from `base` (placing, naming, the page itself) and what it lays out: `slotted`, `header_slots`, `control_slots`, `chrome`, `slicers`, `figures`, `body` (rows, overflow, views); `keys` holds the report.yaml keys and `context` what pages share
      writer.py       `load` and `write`: report.yaml read, every page written, the static parts emitted
    discovery/        discovery models, profiling queries, join detection, type hints, draft model.yaml, profile rendering
    specyaml.py       YAML loader keeping file:line:col marks and raw scalar text; collects spec errors
    checks.py dax.py pbip.py connections.py
  config.py           settings from data/config/settings.yaml, the installed settings.yaml in the CLI's per-user folder (the Spotultra MCP's data folder), SPOTULTRA_CONFIG, env; shipped data files
  datafiles.py        the location of every shipped data file under data/, named once
  help.py             CLI help text from data/help (one file per command)
  commands/setup/catalog.py `spotultra catalog`: first-run steps from data/catalog/steps.md, the current state, the next step from data/catalog/next.yaml and the build subagent's brief from data/catalog/brief.md; `catalog init` and `catalog status`
  errors.py           SpotUltraError hierarchy; Pause (NeedsMcp, NeedsUser), which only cli/app.py catches, and Uncertain
```

## Modularity rules (enforced by tests/test_architecture.py)

| Unit | May import |
|---|---|
| `errors` | nothing |
| `datafiles` | nothing |
| `config` | datafiles, errors |
| `core.dax` | config, datafiles, errors |
| `core.pbip` | config, datafiles |
| `core.specyaml` | config, datafiles, errors |
| `core.mcode` | config, datafiles, errors |
| `core.checks` | config, datafiles, errors, core.specyaml, core.dax |
| `core.connections` | config, datafiles |
| `core.library` | config, datafiles, errors |
| `core.check_rules` | config, datafiles |
| `core.catalog` | config, datafiles, errors, core.storage |
| `core.storage` | config, datafiles, errors |
| `core.profiling` | config, datafiles, errors, core.catalog, core.storage |
| `core.kit` | config, datafiles, errors, core.library |
| `core.raw` | config, datafiles, errors, core.storage |
| `core.datasource` | config, datafiles, errors, core.catalog, core.raw |
| `core.connection` | config, datafiles, errors, core.catalog, core.raw |
| `core.naming` | config, datafiles, errors, core.catalog |
| `core.design` | config, datafiles, errors |
| `core.visual_vocabulary` | config, datafiles, errors, core.catalog |
| `core.settings` | config, datafiles, errors, core.catalog, core.report |
| `core.requirement` | config, datafiles, errors, core.catalog, core.raw, core.datasource |
| `core.project` | config, datafiles, errors, core.library, core.mcode |
| `core.model` | config, datafiles, errors, core.dax, core.specyaml, core.mcode, core.storage |
| `core.report` | config, datafiles, errors, core.dax, core.model, core.specyaml, core.storage |
| `core.discovery` | config, datafiles, core.library, core.dax, core.model, core.project, core.mcode |
| `exchange` | config, datafiles, errors, core.catalog, core.project, core.pbip, core.storage |
| `commands.shared` | config, datafiles, errors, exchange, core.* |
| `commands.requirements` | config, datafiles, errors, exchange, core.* |
| `commands.operate` | the same, and commands.shared |
| `commands.develop` | the same, and commands.shared, commands.operate |
| `commands.sources` | the same, and commands.shared, commands.develop |
| `commands.setup` | the same, and commands.shared, commands.sources |
| `commands.design.example` | config, datafiles, errors, exchange, core.* |
| `commands.design.templates` | the same, and commands.shared, commands.design.example |
| `commands.design.visuals` | the same, and commands.design.example, commands.design.templates |
| `cli` | config, datafiles, errors, help, commands.* |

The command units form a hierarchy without cycles, `commands/` and `commands/design/` hold only packages, package initialisers are empty, and `cli/registry.py` lists every command module under the capability category whose folder it sits in; the same test checks each.

No unit signs in, and only `exchange` reaches the network: its client calls the running Spotultra MCP's local endpoint for tenant work ([tenant work](tenant-work.md)). From `config`, every `core` unit apart from `core.catalog` and `core.library`, and `cli`, use `config.data`, `config.listed` (the shared join of a shown list, from the shipped data) and `config.now`, `config.stamp` and `config.parse` (the one form of a UTC time the CLI writes and reads back, from the shipped data's `exchange/layout.yaml` `time_format`) alone: the package's own shipped data under `src/spotultra/data/` (or the copy `SPOTULTRA_DATA_ROOT` names), apart from `data/settings/`. They do not read the user's settings, the environment, the catalog (its `_settings/` included) or the Spotultra MCP's data folder; those, and the library data, are passed in by commands. The profiling kit's notebook cells under `data/profiling-kit/cells/` are package data the notebook runs, not CLI modules: the unit checks leave `data/` out, and Ruff checks them with only F821 ignored, since the cells share names. `tests/test_architecture.py` checks that these units use nothing from `config` but `data`, `listed`, `now`, `stamp` and `parse`.

Visual authoring follows the same boundary. `core.catalog` reads the catalog's `visual-authoring/index.yaml` and indexed per-visual YAML files. The index supplies shared appearance slots; each visual supplies its named native slots, typed controls and palette capability. Commands expose those definitions and pass them to the report library. `core.report.authoring` validates literal named-slot values against those supplied definitions and lowers them to ordinary native objects and container properties; it reads no files beyond the shipped data named above, measures no images and creates no model bindings. The example command reads the catalog vocabulary, template modes and authoring definitions once per command through `core.visual_vocabulary`. Staging can inspect and promote images independently of the preview model and its bindings. The example command records those choices and compiled properties in the existing staged visual interpretation. `core.report.palette` validates and applies the supplied profile generically; native visual names, palette roles and property targets are data rather than Python maps. The prebound visual catalog supplies model references independently, and appearance overrides do not rewrite its query.

Also enforced: no comments or docstrings in code, no IDs or service URLs in code.


## Image-processing hierarchy

`core.design` is the tooling behind `spotultra example`. The client LLM decides what the report's header, navigation, figures, slicers, chart area and controls are by looking at the image; the package measures, crops, estimates the backing, records the regions the LLM chooses and renders each layer. Nothing here reads text or classifies content. Image geometry drives measurement scale; uncertain framing or backing is exposed for correction through built-in box, radius and surface choices.

| Responsibility | Modules |
|---|---|
| Basic values and geometry | `constants` names the raster workflow values, the layer names and the file names; `geometry` supplies pure span and connected-component operations |
| Colour | `shades` supplies colour parsing, dominant colours, distances and measured noise |
| Canvas | `framing/` loads an image with its orientation and alpha normalised (`loading`), parses and crops boxes (`boxes`), reads what surrounds a candidate canvas (`surround`), finds a frame by its perimeter or tone (`frames`), chooses the report canvas (`canvas`), rounds a chosen canvas (`rounding`) and cleans or mattes rounded frame corners (`cleanup`) |
| Backing | `margins/` reconstructs the empty canvas from its margins (`background`), reads the side margins (`sides`), parses the surfaces the client chooses (`surfaces`) and paints flat colours and measured surfaces over the backing (`painting`) |
| Ruler | `measure` reports the frame, the runs of colour along a line, what a box holds (colours, content bounds, content share against the backing) and a zoomed crop |
| Backing | `backing` fits the backing of a box as one colour or one linear gradient from sampled pixels, ignoring content, for the ruler's `surface` measurement |
| Elements | `elements` finds the separate elements inside a layer's region, their position and size, measured against the canvas background or the panel colour just outside the region; how each looks (fill, outline, ink); and the parts inside an element, measured against its fill without its frame |
| Layers | `rendering` cuts regions onto a transparent full-size canvas, checks a saved layer against its recorded geometry and draws the staged text-layout overlay |

`tests/test_design_architecture.py` declares each module's permitted imports, for this package, for `core.catalog`, for `core.profiling`, for `core.kit`, for `core.model`, for `core.report`, for the example command package, for the templates package, for the `commands.shared.session` and `commands.shared.publish` packages and for the `connection` command package, and checks that the actual and declared graphs are acyclic, that imports are static and that initialisers are empty. The command layer (`commands/design/example/`) owns the workflow: targets, stage records, next-step texts, edits and warnings. Its modules are listed under the next heading. `choices.py` supplies pure candidate, proposal and validation operations for the client's explicit navigation states and per-element slicer, figure, visual and control designs. Navigation choices may use ruler-measured inner boxes inside an existing element; `refine.py` measures these as parent-linked `design_samples` while retaining the outer navigator geometry. Proposals use measured geometry and appearance; they do not establish report semantics. The command also records optional client-selected ordered chart palettes through `--palette`, retaining provenance and invalidating choices after chart geometry/element edits. `figures/` validates the client's per-card interpretation of `canvas-figures.png` and measures panel/text colours to materialise ready native card styles during staging. The existing `stage.json` holds each card's design, saved `figure_styles` and a source fingerprint; review and promotion require current styles. Shape, value/label order, alignment, fonts and spacing are established there, and template generation copies these saved styles onto figure slots without reinterpreting the image. `controls/` validates the client's interpretation of `canvas-controls.png`, measures label/icon colours and materialises ready child control visuals during staging. The same stage record holds `design`, `control_visuals` and a source fingerprint; complete children and current visuals are required before review/promotion. `core.report.controls` defines the native control and action-binding contract. Intent and observed state do not invent hidden behavior: unbound references are shown faithfully in preview, while real report pages must resolve functional bindings. `layout.py` resolves named text rooms during layer generation and validates saved geometry against its input fingerprint without recalculating it on read. The stage stores the rooms and a `canvas-text-layout.png` overlay before review; all captured layers can constrain those rooms. `commands/design/templates/from_example.py` consumes those saved text boxes when translating a selected reviewed stage into template values, preserving each slicer's appearance and layout on its own slot, and `core.report` validates and renders those slot settings.

## The example command package

`commands/design/example/` is `spotultra example`. Each module has one responsibility and imports only the modules the test declares for it.

| Responsibility | Modules |
|---|---|
| Texts | `texts` reads the walkthrough, the next-step texts, the design guidance and the brief output from `data/example/` |
| The stage | `staging` holds the targets, the stage record, its lock and the stage's files; `transaction` records an incomplete generation, refuses work on one and loads the staged canvas and background |
| Geometry | `cutouts` supplies the region arithmetic, the excludes a child layer cuts out of its parent and the cross-role overlaps |
| Per-role design | `navigation` validates, suggests and materialises the navigation's reviewed design in one module; `controls/`, `figures/`, `headers/` and `slicers/` do the same for their roles as packages of `design` (the reviewed design validated and suggested), `styles` (the native style materialised from the layer's pixels) and `checks` (the fingerprint and whether saved styles are current), with `samples` and `components` beside them for figures; `visuals/` does the same for chart and grid panels: `samples` (boxes, sample boxes, text roles, outline, shadow, surface), `content` (chart and grid appearance), `design` (the reviewed design validated, suggested and observed), `styles` (the native style materialised from the layer's pixels), `checks` (the fingerprint and whether saved styles are current); `choices` dispatches to them; `layout` resolves the named text rooms |
| What is outstanding | `readiness` lists the unnamed, untyped and undecided layers and the text-layout problems; `warning` projects the active warnings; `palette` measures or returns the chart palette |
| Steps | `canvas` (canvas and background), `layers` (layers and render) with `refine` for one layer's edit, `ruler` (measure), `review` |
| Reads | `state` reports where an example stands and what is next; `arrangement` hands a reviewed stage to the template |
| Command | `command` validates the invocation, runs one step under the example's lock, and owns the arguments and handler |

## Extension by data

| To add | Edit |
|---|---|
| a data source connector, including the connection type it reads and how a connection's path fills its parameters | `spotultra/data/library/sources/<name>.yaml` (`connection: {type, path, params, format}`) |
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
| a kind of source the profiler can ask, or a Fabric connection type it reaches | a source file and a `manifest.json` entry in the catalog's `profiling/user/`, as `profiling/README.md` says (shipped set: `spotultra/data/profiling/shipped/`); the structure a source file must have and the made-up table its questions are rendered for: `spotultra/data/catalog/profiling.yaml` |
| what a profiling run in Fabric may read and measure | `profiling` (`budget`, `options`) in `_settings/discovery.yaml` in the catalog (shipped: `spotultra/data/settings/discovery.yaml`); the notebook's code and data, the request and result names and the type map: `spotultra/data/profiling-kit/` |
| how deployed items are named | `_settings/naming-conventions.yaml` in the catalog (shipped default: `spotultra/data/settings/naming-conventions.yaml`) |

`tests/test_extension.py` proves a new visual type, source template, setting and rule work with no code change. Binding a model's data sources needs nothing per connector: each data source is bound with the type and path the service reports for it (`tests/test_connections.py`).

## Built-in corrections

The `core.report.text_metrics` module estimates native textbox line height and text wrapping. The stage resolver uses the reviewed point size and clear space around the measured glyphs to fit a line. The report writer also checks the replacement text after applying case and spacing. Power BI uses the browser’s font metrics. These estimates can be verified against the rendered preview.

Two defects are decided before deployment, from the specs alone. `core/model/declare.companions` adds a hidden companion measure (`VAR _v = [Base] RETURN IF(ISBLANK(_v), 0, _v)`, named by `rules.yaml` `card_zero.suffix`) for every visible measure whose outer function is a count (`card_zero.functions`), or whose outer value is another count measure, resolved transitively; `core/report/fields.Fields.card` binds a card to the companion, labeled with the base measure's name, and every other visual keeps the base measure's blank, so no measure is ever written with `COALESCE` or `+ 0`. `core/model/shape` recognizes the companion shape in a deployed model, so report projects on a SpotUltra-built model get the same binding. `core/report/cost.grid_warning` flags a `grid` visual with no measure whose columns reach `grid_cost.min_columns` from `grid_cost.min_tables` tables; `check` and `ship` return it as a warning.

`check`, `model build` and `deploy` report `measures` (authored); the companions are not counted in it and not reported.

## Report projects

A semantic model and the reports on it are authored apart. A model project holds model.yaml and checks.yaml; a report project holds report.yaml and a `model:` reference in spotultra.yaml (name, and `model_workspace` when the model is elsewhere). The separation is enforced: `project.load` refuses report.yaml in any model project, a model project's `ship` ends with the `init --requirement ... --model` command that creates the report project, `guide -p` prints the whole guide until `discover` has written model.yaml (a builder given only the project folder otherwise never sees the workflow) and moves to the `report-project` step once the model is shipped, and `spotultra catalog` proposes the report project (`no_report_project`, with the model name read from the model project's state) and hands its build to a subagent with `data/catalog/brief-report.md`. `init --requirement ... --model` records `model_project`, the semantic-model project that deploys that model. `commands/shared/target.py` resolves the referenced model and reads its shape with four `INFO.VIEW` DAX queries through the same executeQueries endpoint `verify` uses, which needs only Build permission and works for models SpotUltra did not build; `core/model/shape.py` turns those rows into the same `Model` type the report writer and `dictionary` already consume, so nothing downstream knows which loader ran. There is no cache and no interface file: `check` reads live. Report projects refuse every model command, ship the report bound to the referenced model (cross-workspace when needed), verify visuals only, and take the report's name from the catalog's naming convention over the project name, so sibling reports on one model do not collide.


`commands/design/example/slicers/` validates separate slicer header/value glyph samples, input/outer surfaces, typography, mode and observed field type. Staging materialises current `slicer_styles` and a fingerprint from the published layer pixels. `commands/design/example/visuals/` does the same for chart/grid panels, including text visibility, surfaces, chart marks and grid formatting. Read/review/promotion validate saved styles without remeasuring pixels. `from_example` copies ready payloads to `Slot.slicer` and `Slot.visual`; native rendering applies them after defaults. Preview chooses compatible source families and actual model field types, and real range slicers reject text fields rather than rely on service fallback.

`commands.design.example.navigation` validates reviewed item bounds and label/icon evidence, measures aligned row and column candidates, and stages the neutral backing, active decoration and two state illustrations. `core.report.navigation` validates the promoted navigation slots and builds page-linked buttons using their live page names and selected state.

Header groups are completely interpreted in staging by `commands.design.example.headers`; named page title/subtitle remain independent. Staged image assets carry hashes, and unresolved dynamic content keeps intent separate from measure binding. `core.report.headers` renders native shapes/text/images and refuses missing actual bindings. There is no successful anonymous-header fallback. Exact visual identity, panel palette and scoped grid-column effects are saved by `commands.design.example.visuals`; promotion only copies these definitions. `core.report.palette` emits typed member/measure selectors, while `commands.shared.report_members` resolves actual values from the bound model through the public service facade for preview/build/check. Core rendering has no service imports.

Preview invariant: one shared synthetic model plus a predefined, model-bound visual catalog plus the selected template's appearance produce the report. `commands.design.templates.library.catalog.Catalog` validates the library as a whole, caches its fixed field references and selects immutable definitions. `preview.assembly.composed` assembles those entries; it never infers or constructs new business bindings from an image. Field-role aliases may be translated while literal bound fields remain unchanged. `visual_catalog` provides catalog-only inspection/checking and an explicit managed installer; package data is used for installation only, never as a runtime fallback. Runtime styling uses cloned definitions and cloned layout settings.

Native formatting support is defined once in `core.report.template.options`, as `visual_options` and `visual_effect_problems`. Staging, template validation, report guidance and native generation use those same decisions. Native tableEx and pivotTable support heatmaps and data bars independently of incomplete option lists in existing template data. Heatmaps bind separately to numeric Values fields, preserving text/date columns and grid typography. The focused pipeline contract test sweeps registered visual kinds and supported effect combinations from generic staged designs through shared-model composition and native output.
