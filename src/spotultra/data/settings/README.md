# SpotUltra catalog settings

Everything in this directory is a default the user may change. `spotultra catalog init` wrote it from SpotUltra's shipped defaults; from then on SpotUltra reads these files, and only these, at run time. A setting that fits one file is one file here; a setting with many parts gets its own directory.

```
naming-conventions.yaml   how deployed items are named from the project name: one pattern per kind over {name}
                          (semantic_model, report, discovery, probe); {requirement} is also available
report-templates/         how interactive reports look and what they may contain, one directory per template, named by GUID
  report-templates.json   which template is the default: `default`, its GUID
  <template-id>/
    report-template.json  the template's record: report_template (its GUID), name, created_utc, modified_utc
    theme.yaml            colours, fonts, the layout numbers and page budgets the report writer uses, and the arrangement
                          words: slicers in the header or in a row, page navigation in the header or none, cards as panels or a band
    visuals.yaml          the visual vocabulary of report.yaml: each key, its Power BI visual, style, field roles and options;
                          Power BI's core data visuals are all here
    rules.yaml            authoring policy: the card zero-display companion, the slow-grid warning, the discovery recency gap,
                          when charts show data labels by default, the slicer words and their default modes, the limits
                          on views per page, figures per strip and reference labels per card, the report behaviours,
                          the words and formats of prior-year measures, the default formats, the model's and the draft's words,
                          the slow-visual threshold
    power-bi-theme.yaml   the Power BI theme written into every report, as Power BI reads it; values written as {{colors.ink}},
                          {{fonts.grid}}, {{layout.radius}}, {{data_colors}} or {{name}} are slots filled from theme.yaml at build
    styles.yaml           how each visual the report writer makes is formatted (cards, strips, text, banners, slicers, buttons,
                          trends, gradients, reference lines, the page), in Power BI's objects nesting with the same slots,
                          the data bars, the visual subtitle, the page navigator, the band behind a slicers row, and the
                          wording on view, open and back buttons and tooltip pages
preview/                  what `spotultra report-template preview` deploys to show a template: a semantic model with small
                          invented data written into it (no data source), and a report on it with every visual kind and
                          styled element; not a project, the same in every catalog, never edited
```

`spotultra catalog init` wrote the shipped template, `spotultra-default`, under a GUID minted for this catalog and named it in `report-templates.json`. Every report built from this catalog uses the default template; choosing a template per report project comes later.

Templates are made and changed with `spotultra report-template`, not by hand: `new --name <name>` copies the default (or `--from <id|name>`) into a new template, `set <id|name> --value <file>.<path>=<value>` or `-f <values.yaml>` changes values, validated as a whole before anything is written, `default <id|name>` names the default, `check` validates. A file the command rewrites carries a header saying so. A file that is missing is an error, not a fallback.
