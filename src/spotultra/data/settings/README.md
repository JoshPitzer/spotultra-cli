# SpotUltra catalog settings

Everything in this directory is a default the user may change. `spotultra catalog init` wrote it from SpotUltra's shipped defaults; from then on SpotUltra reads these files, and only these, at run time. A setting that fits one file is one file here; a setting with many parts gets its own directory.

```
naming-conventions.yaml   how deployed items are named from the project name: one pattern per kind over {name}
                          (semantic_model, report, discovery, probe); {requirement} is also available
report-templates/         how interactive reports look and what they may contain, one directory per template
  default/
    theme.yaml            colours, fonts, and the layout numbers and page budgets the report writer uses
    visuals.yaml          the visual vocabulary of report.yaml: each key, its Power BI visual, style, field roles and options
    rules.yaml            authoring policy: the card zero-display companion, the slow-grid warning, the discovery recency gap
```

Edit a file to change a default. A file that is missing is an error, not a fallback.
