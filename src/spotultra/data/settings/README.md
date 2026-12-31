# SpotUltra catalog settings

Everything in this directory is a default the user may change. `spotultra catalog init` wrote it from SpotUltra's shipped defaults; from then on SpotUltra reads these files, and only these, at run time. A setting that fits one file is one file here; a setting with many parts gets its own directory.

```
discovery.yaml            what `discover` reads: `sample_rows`, the rows read of each table (a project's `sample_rows` overrides it)
                          and `profiling`: the `budget` and `options` of a profiling run in Fabric, what it may read and measure.
                          `profiling.options.approximate_distinct` defaults to false. Exact distinct counts cover the approved rows.
                          Set it to true to allow estimates where supported. Refresh a stored profile to apply a changed preference.
                          `profiling.options.listed_values` sets the maximum distinct count for listing all values and their frequencies
                          in Power Query discovery and Fabric profiling. Power Query also uses it as the distinct text sample size for type hints.
                          Set it to 0 to omit value lists and infer types from the minimum and maximum alone.
naming-conventions.yaml   how deployed items are named from the project name: one pattern per kind over {name}
                          (semantic_model, report, discovery, probe, and profiling_lakehouse, profiling_notebook and profiling_pipeline,
                          the profiling workspace's items); {requirement} is also available
_processing/_images/      the example report images the user shared, kept by `spotultra example --file <image>` as raw material
                          any template may be judged against: manifest.json names each by GUID with its sha256 and the time
                          it was shared (the same image is stored once), _raw/ holds them as shared, _stage/<guid>/ holds what
                          the steps made of each, with stage.json saying which targets are captured, absent or pending
preview/                  what `spotultra report-template preview` deploys to show a template: a semantic model with small
                          invented data written into it (no data source), and a report on it with every visual kind and
                          styled element; not a project, the same in every catalog, never edited
```

Visual-authoring capabilities live in `catalog/capabilities/interactive-reports/visual-authoring/`: `index.yaml` and one YAML definition per native visual. `catalog init` installs and migrates them; `visual-catalog install` restores shipped definitions.

Report templates live at the data folder root, beside `catalog/`:

```
_templates/interactive-reports/_logos/  the catalog's logos, one image per logo named by the logo, and default-logo.json naming the default;
                          it ships with spotultra-logo as the default. A template made from an example whose header had a logo
                          stores its own copy in assets/, the default at creation unless `--logo <name>` names another;
                          `spotultra report-template logo` lists them, adds one and changes the default
_templates/interactive-reports/         how interactive reports look and what they may contain, one directory per template, named by GUID
  report-templates.json   which template is the default: `default`, its GUID
  palette-baseline.yaml   initial primary and named colours used to identify which template colours follow a reviewed image palette
  <template-id>/
    report-template.json  the template's record: report_template (its GUID), name, created_utc, modified_utc
    theme.yaml            colours, fonts and the brand: the company name and the logo the header or footer shows
    layout.yaml           where things go on a page: the canvas, the regions a page is carved into (header, headline, figures,
                          slicers, body, footer) and their order, what the header and footer hold and on which side, how
                          slicers and figures wrap, how many visuals share a row and what happens past what fits, the
                          buttons, the page budgets, the tooltip page and the fit estimates
    visuals.yaml          the visual vocabulary of report.yaml: each key, its Power BI visual, style, field roles and options;
                          Power BI's core data visuals are all here
    rules.yaml            authoring policy: the card zero-display companion, the slow-grid warning,
                          when charts show data labels by default, the slicer words and their default modes, the limits
                          on views per page, figures per strip and reference labels per card, the report behaviours,
                          the words and formats of prior-year measures, the default formats, the model's and the draft's words,
                          the slow-visual threshold
    power-bi-theme.yaml   the Power BI theme written into every report, as Power BI reads it; values written as {{colors.ink}},
                          {{fonts.grid}}, {{layout.canvas.radius}}, {{data_colors}} or {{name}} are slots filled from theme.yaml and
                          layout.yaml at build
    styles.yaml           how each visual the report writer makes is formatted (cards, strips, text, banners, slicers, buttons,
                          trends, gradients, reference lines, the page), in Power BI's objects nesting with the same slots,
                          the data bars, the visual subtitle, the page navigator, the band behind a region, and the
                          wording on view, open and back buttons and tooltip pages
    assets/               the template's images (png, jpg, gif, svg) for its logo and page background, added with
                          `spotultra report-template asset <template> --file <image>` and named by theme.yaml's brand.logo
                          or layout.yaml's canvas.background.image
```

`spotultra catalog init` wrote the shipped template, `spotultra-default`, under a GUID minted for this catalog and named it in `report-templates.json`. A project builds with the template its spotultra.yaml names as `report_template` (`spotultra init --report-template <id|name>`), else with the default.

Templates are made and changed with `spotultra report-template`, not by hand: `new --name <name>` copies the default (or `--from <id|name>`) into a new template, `set <id|name> --value <file>.<path>=<value>` or `-f <values.yaml>` changes values, validated as a whole before anything is written, `default <id|name>` names the default, `check` validates. A file the command rewrites carries a header saying so. A file that is missing is an error, not a fallback.
