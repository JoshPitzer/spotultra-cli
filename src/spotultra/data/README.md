# SpotUltra data (shipped inside the package)

Content the SpotUltra CLI reads at run time, from this folder in the installed package or from `SPOTULTRA_DATA_ROOT` when set.

- `GUIDE.md`: the authoring guide (`spotultra guide`)
- `config/settings.yaml`: cloud endpoints, token audiences, Azure CLI metadata paths and HTTP behaviour; the selected tenant is catalog data in `scaffold.json`
- `catalog/steps.md`: the model/report first-run instructions printed by `spotultra catalog`, followed by the state it reports; a bare `spotultra` prints the top level of the capabilities instead
- `capabilities/`: what SpotUltra can do, one YAML file per level, printed by a bare `spotultra` and by `spotultra capabilities`. `index.yaml` is the top: `intro` (what SpotUltra is), `categories` (each a `title` and a one-line `does`), `not_supported` and the `next` texts. Each category is a folder whose `index.yaml` holds `about` and `subcategories` (each a one-line `does`). A subcategory is either a file `<name>.yaml` with `ask` (what to bring to the user first), `run` (the commands), `more` (where the detail is) and `related` (paths from the top that usually follow), or a folder with an `index.yaml` of its own, which opens one more level. Add a category or subcategory by adding its line to the index above it and its file or folder beside that index; no code change is needed
- `catalog/next.yaml`: the next-step line `spotultra catalog` chooses from that state (`no_catalog`, `not_signed_in`, `no_requirement`, `no_raw`, `no_overview`, `no_data_source`, `no_connection`, `no_profile`, `no_source_documentation`, `no_project`, `build`, `no_report_project`, `built`)
- `catalog/brief.md`: the build subagent's whole instruction for a semantic model project, printed by `spotultra catalog` while the project has no shipped evidence; placeholders `{requirement_path}`, `{source_paths}`, `{profile_paths}`, `{project_folder}`, `{spotultra}`
- `catalog/brief-report.md`: the same for an interactive report project; adds `{model}` and `{workspace}`, the deployed model the report binds to
- `example/steps.md`: how an example report image a user shared becomes layered reference material, printed by `spotultra example --steps`; `example/next.yaml`: the next-step line `spotultra example [<example>]` chooses from an example's state (`no_examples`, `no_canvas`, `no_background`, `no_layers`, `unfound`, `unconfirmed`, `review`, `staged`), with placeholders `{example}`, `{stage}`, `{pending}`; `example/targets.yaml`: everything that can be extracted from an example image, each the image it names and the step that writes it, which every example's stage.json tracks by status
- `capture/page.html`: the page SpotUltra loads in the operating system's own web view to render one page of a deployed report for `report-template compare`; it never holds the access token, which is passed into the running view; `capture/powerbi.min.js`: Microsoft's powerbi-client (MIT), shipped so the capture loads no script from the network
- `scaffold/catalog.md`: the catalog's README, printed by `spotultra about`
- `settings/`: the image of a catalog's `_settings/` directory, every default the user may change; `catalog init` copies it file for file into the catalog, and from then on SpotUltra reads the catalog's copy. `README.md` describes it; `naming-conventions.yaml` names deployed items; `report-templates/spotultra-default/` holds `theme.yaml` (colours, fonts and the brand: company name and logo), `layout.yaml` (where things go on a page: the canvas, the regions a page is carved into and their order, what the header and footer hold, how filters and figures wrap, the buttons, the page budgets, the tooltip page and the fit estimates), `visuals.yaml` (the visual vocabulary of report.yaml and its Power BI mapping), `rules.yaml` (the card zero-display companion, the slow-grid warning, the discovery recency gap, the data-label default, the slicer words and modes, the authoring limits, the report behaviours, the prior-year measure words, the default formats, the model's words, the draft's names and formats, the slow-visual threshold), `power-bi-theme.yaml` (the Power BI theme written into every report, with `{{colors.ink}}`-style slots filled from `theme.yaml` and `layout.yaml` at build) and `styles.yaml` (how each visual the report writer makes is formatted, in Power BI's objects nesting with the same slots, and the wording on buttons and tooltip pages); a template's `assets/` folder holds the images its brand and page background name. Report templates are the one part not copied file for file: `catalog init` writes the shipped template under a GUID minted for the catalog, with a `report-template.json` record (id, name, created and modified times) and `report-templates.json` naming it the default.
- `help/spotultra.yaml`: the CLI description, shared option help (`--json`, `-p`, `--model`, `--replace`) and the command-reference headings
- `help/commands/<name>.yaml`: one file per command: `help` (its one-line summary), `arguments` (help per positional or flag), optional `group` (`catalog` or `tool`, left out of the guide's command reference) and `description`
- `library/sources/*.yaml`: source templates (`spotultra sources`)
- `library/probe.yaml`: the generic probe: `walker_m`, one Power Query function applied to any connector's `Source`, walks navigation tables and file listings to `max_depth` and `max_rows` per level and returns one row per folder, file, table or view; `formats` maps file extensions and object kinds to a format, `delta_marker` names the folder that marks a Delta table

## Source template format

| Key | Meaning |
|---|---|
| `description` | one line shown by `spotultra sources` |
| `verified` | true once exercised end to end against a live source |
| `parameters` | `{Name: {about, default, type}}`; become M parameters, set from `source.params` in spotultra.yaml |
| `source_m` | the one connector call, using only parameters; becomes the `Source` expression |
| `list_m` | Power Query from `Source` returning one row per table with a `Name` column |
| `list_columns` | extra `list_m` columns available to `table_m` (default `[Name]`) |
| `table_m` | Power Query for one table from `Source`; `{{Name}}` and other list columns, always inside string literals, are filled from each listed row |
| `freshness_m` | optional Power Query from `Source` returning `Name`, `LastModifiedUtc` |
| `connection` | `{type, path}`: the Power BI data source type the connector produces and its connection path as a format over the data source's `connectionDetails` fields (`"https://{server}{path}"`), so `ship` can bind the model to an existing connection of that type; `params` maps each template parameter to a format over the fields that path captures, so `connection discover` and `catalog` can fill the parameters from a stored connection; `format` names what the template reads (parquet, delta, csv, table), so the probe can pick the template from what it finds; `spotultra connections --model` prints the fields when a type has no format yet |

Add a connector by adding a file; no code change is needed. Mark it `verified: true` only after `discover`, `ship` and the connection binding have run against a live source.

## Visual registry format

`settings/report-templates/spotultra-default/visuals.yaml` maps each report.yaml visual key to a Power BI visual: `visual` (PBIR visual type), `style` (`chart`, `grid` or `plain` formatting), `roles` (report.yaml key to PBIR query role), optional `options`, `labels: false` (no data labels by default) and `axis: true` (data labels replace the value axis). Add a visual type by adding an entry.
