# Settings

`_settings/` at the catalog root holds every default the user may change. SpotUltra reads these files, and only these, at run time; the package is never a fallback, and a missing file is an error.

## How settings get into a catalog

`src/spotultra/data/settings/` in the package is the image of a catalog's `_settings/`. `catalog init` copies that tree file for file, with one exception: the shipped report template, `report-templates/spotultra-default/`, is written under a GUID minted for the catalog, with its `report-template.json` record and `report-templates.json` naming it the default. Adding a default to the product is adding a file there; `init` needs no change. The package keeps shipping the defaults because `init` needs them, but nothing at run time reaches past the catalog.

## What is there

```
_settings/
  README.md                   what each setting holds
  naming-conventions.yaml     how deployed items are named from the project name
  report-templates/
    report-templates.json     which template is the default: `default`, its GUID
    <template-id>/
      report-template.json    the template's record: report_template (its GUID), name, created_utc, modified_utc
      theme.yaml              colours, fonts, the layout numbers and page budgets the report writer uses
      visuals.yaml            the visual vocabulary of report.yaml: each key, its Power BI visual, style, field roles and options;
                              Power BI's core visuals are all here
      rules.yaml              authoring policy: the card zero-display companion, the slow-grid warning, the discovery recency gap,
                              the data-label default per chart shape, the slicer words and their default modes, the authoring
                              limits, the report behaviours, the prior-year measure words, the default date format
      power-bi-theme.yaml     the Power BI theme written into every report, with slots filled from theme.yaml at build
      styles.yaml             how each visual the report writer makes is formatted, with the same slots
  preview/
    model.yaml                the template preview's semantic model: small invented data written into the model, no source
    report.yaml               the template preview's report: every visual kind and styled element, on that model
```

A setting that fits one file is one file here; a setting with many parts gets its own directory.

### Naming conventions

One pattern per kind over `{name}`, the project name; `{requirement}`, the requirement id, is also available. Every kind needs a pattern. The default keeps a model and its report from ever sharing a name:

```yaml
semantic_model: "{name} Semantic Model"
report: "{name} Report"
discovery: "{name} Discovery"
probe: "{name} Probe"
```

`check` holds every project to the convention and names the expected value, so changing a convention is a decision the user makes in this file, not something an agent drifts from.

### Report templates

A report template is how interactive reports look and what they may contain: the theme, the visual vocabulary and the authoring rules that `check`, `report build`, `ship`, `discover` and the guide's visual list read. Templates are folders named by GUID, each with a `report-template.json` record holding its id, name, and created and modified times. `report-templates.json` names the default template by id, and every report built from the catalog uses it, so editing it changes every report. `catalog init` writes the shipped template, named `spotultra-default`, and names it the default. `catalog init --force` rewrites the shipped files into the template named `spotultra-default`, keeping its id and `created_utc` and setting `modified_utc` (a new folder when none carries that name), and leaves the default as it is unless it names no template.

Templates are made and changed with `spotultra report-template`, never by hand. `report-template` lists them, the default first. `report-template new --name <name>` copies the default template's five files (or another's, `--from <id|name>`) under a new GUID with its own record; `--default` names it the default at once. A name already in use, or one that is an id, is refused, and so is a source template that does not validate, so a copy is always a valid template. `report-template set <id|name>` changes values: `--value <file>.<path>=<value>`, repeatable with each path given once, where the first segment is the file (`theme.colors.accent=#1B8CF5`, `rules.limits.views=6`, `theme.data_colors=["#1B8CF5", "#F28C28"]`), or `-f <values.yaml>`, a file whose top-level keys are the template files, holding the values to set in the same nesting as the files themselves. A `--value` is read as YAML, so numbers, booleans, lists and mappings are typed; what YAML cannot read is text, so a colour, a slot (`{{colors.ink}}`), a wording with a placeholder (`{measure} Prior Year`) and a font stack are written as given. A value with a leading or trailing space is quoted, as in `rules.model.key_suffix=" Key"`. Either form is merged into the template the way a project's `theme:` override is: a mapping merges key by key, any other value replaces. The merged template is validated before anything is written, by the same `template_problems` every read uses; a problem is refused with the file and the path and nothing is written. On success only the files whose values changed are rewritten, each with a header saying the command maintains it (their comments do not survive the rewrite), `modified_utc` moves, and `changed` lists the paths whose value differs from before, `files` the files written. `set` acts on any template by id or name, the shipped default included. `report-template default <id|name>` names the default. `report-template check [<id|name>]` validates one template or every one, and exits 2 naming each problem.

A template is complete data. `theme.yaml` holds the values: the brand colours, the fonts, the layout numbers the report writer places visuals with (canvas, margins, gaps, row heights, budgets, and `columns`: above zero, a visuals row is that many equal columns and each visual's `width` is the whole number it spans, at most `columns` in a row; card, slicer and strip rows share a row equally; zero keeps free widths), the grid it snaps to (`grid`, `top`, `title_inset`, `row_fill_min`, the tooltip page's own margin, gap and top), and the `fit` estimates behind card labels and display units. The writer holds no number of its own. `power-bi-theme.yaml` holds the Power BI theme's structure as Power BI reads it (`name`, `dataColors`, `textClasses`, `visualStyles`), with slots where a value comes from `theme.yaml`: a value written as `{{colors.ink}}`, `{{fonts.grid}}`, `{{layout.radius}}`, `{{data_colors}}`, `{{data_colors.0}}` or `{{name}}` is replaced at build by the value at that path, and every other value is written as it is. The structure is SpotUltra's, written by `catalog init`; the slots are what an agent sets. `check` refuses a slot that names no theme value, with the file and the slot's path, and a filled theme without data colours; the theme's name is the file name the writer gives it. A project's `theme:` override changes the values before the slots are filled, so it reaches the Power BI theme too.

`styles.yaml` holds how each visual the report writer makes is formatted: one section per kind (`page`, `page_title`, `text`, `banner`, `slicer`, `headline`, `card`, `strip`, `trend`, `reference_labels`, `button`, `button_active`, `grid` and `chart` for the data visuals of those styles (their `objects` and `container` reach every such visual), `heatmap`, `reference_line`, the default `container`, and the `text_runs` of a text box), in Power BI's own `objects` nesting with the same slots. A plain value is written plainly and the writer wraps it into Power BI's literal form; a colour is written as `{solid: "{{colors.ink}}"}`; a `selector` is written as Power BI expects it; `low` and `high` are gradient stops the writer binds to a field. The writer adds only what it computes: titles, display units, the field a gradient or reference line is bound to, link targets. Code places and binds; the template styles. `check` refuses a missing section and a slot that names no theme value.

Every read of the template validates it, so `check`, `report build`, `ship`, `discover`, `edit` and `guide` all refuse a bad template the same way: every key the writer reads from the five files is checked by name and kind (a number where a number is read, true or false for a behaviour, a slicer default that is one of the modes, a wording that uses only its placeholders, a visual kind with its Power BI visual, style and roles), so a missing or malformed value is a named refusal with the file, never a Python error. A project's `theme:` override in `spotultra.yaml`, and the `theme:` and `size:` of `report.yaml`, merge into nested values (`layout: {fit: {inner: 40}}` changes one number); the same merge is what the writer builds with, what `check` validates and what the guide prints. Unknown keys are refused at every level of the five files, except where a template may add its own: `colors`, `fonts` and `layout` in theme.yaml, which slots may name, and power-bi-theme.yaml, which is Power BI's own format. Partial slots such as `{{fonts.grid}}pt` are refused.

`rules.yaml` holds authoring policy, the defaults the writer applies when `report.yaml` does not say: `labels` (whether a chart shows data labels by default, with its own answer for a time axis, a series split and several measures; `labels: true|false` on a visual overrides it), `slicers` (the words a slicer may carry after its column, each mapped to Power BI's mode, the default when none is written, and the default for a date column), `limits` (how many views a page holds, how many figures a strip holds, how many reference labels a card holds, whether a card or strip label must fit on one line), `behaviour` (whether slicers on one column stay in step across pages and whether that covers the field and the filter, whether a button's click filters other visuals, whether a page's charts carry its card measures as hover tooltips, whether a labelled single-measure bar or column chart gets the value gradient, whether a visual the report names shows that name as its title, and the report's own settings), `prior_year` (the names, descriptions, formats, points scale and display folder of the measures `compare:` declares in model.yaml, over `{measure}`), `formats` (the display format a date column gets when model.yaml gives none), `model` (the words the model writes that a report can show: the measures table and its description, the folder of code columns, the key and sort suffixes, the culture, where a code column's `else` label sorts), `draft` (what `discover` writes into the draft model.yaml and what `compare:` relies on: the date table, its date column and calendar expression, the other calendar columns' names and formats, the quarter label over `{year}` and `{quarter}`, whether source names are split into words, the split date-time suffixes, the freshness table and measure), `verify` (the seconds from which a visual's query is reported slow), with `card_zero`, `grid_cost` and `recency` as before. `check` refuses a missing section.

The authoring guide states none of these numbers itself. `spotultra guide` prints a template section from the catalog's template at print time (canvas, budgets, header slicers, limits, label fits, the visual vocabulary), so a changed template changes the guide the builder reads, and the guide stays within its size budget because the section replaces words in the body rather than adding to them.

`styles.yaml` also holds `databars`, the column formatting (Power BI's `columnFormatting` with its `dataBars`) the writer binds to each measure when a table or matrix says `databars: true`; a container's `subTitle` entry, which a visual's `subtitle:` in report.yaml fills; and in `text_runs` an optional `transform` (upper, lower or none) applied to the text. `rules.yaml`'s slicer modes may map a word to a mapping with the Power BI mode and the slicer objects that word adds, which is how a tile slicer is the word `tiles`. A visual kind in `visuals.yaml` may not be named after a key every visual takes, a field key or an option.

`styles.yaml` also holds `wording`: the words the writer puts on view, open and back buttons and their tooltips, with `{label}` for a view's name and `{name}` for a page's. `theme.yaml`'s `fit.samples` are the values assumed when sizing a card for a percent, currency or other measure and for a column.

### The template preview

A template is judged by looking at a report built with it, so the catalog carries the material to show one without a data source. `_settings/preview/model.yaml` is a semantic model whose tables are written into the model as Power Query literals and formulas: a two-year calendar, four regions, six products, eight customers and a sales fact of a few hundred rows with amounts from a fixed arithmetic, the same on every refresh. It has measures of each format the writer sizes (currency, percent, counts, text labels), the prior-year comparisons, the count companions, a banner label and a headline. `_settings/preview/report.yaml` is a report on that model that shows every visual kind the template's vocabulary names (`azure_map` aside), slicers in every mode, cards with reference labels, a strip, a headline, a text box, data bars, a heatmap, a reference line, a subtitle, views switched by buttons, a tooltip page, a page opened from the footer and a drillthrough page. Neither is a project: nothing judges their content, `check` never reads them, and they are the same in every catalog. They exist so that `report-template preview` can deploy the model to the user's My Workspace once and the report with any template, so a user sees what a template does before a real report is built with it; the preview is not inventoried, and its deployed ids are kept under `_settings/preview/`. A test holds the report to the vocabulary, so a kind added to `visuals.yaml` is added to the preview.

## What is coming

- A report project choosing its template by id, so several templates sit side by side and a project says which it uses. Today every project reads the default named in `report-templates.json`, so a second template is used by making it the default.
- `report-template preview [<id|name>]`: deploy the preview model to My Workspace and the preview report built with the named template, re-deploying the report on every change, so the user sees a template before it serves a real report.
- The guidance that tells the orchestrating agent how to make a house style with the user: ask for examples of Power BI reports they like and what they like and dislike, write the template, preview it, change it with them, one thing at a time.
- Per-project overrides for styles and rules, as `theme:` already has.
- Removing a template, and maintaining the other settings with the client agent.
