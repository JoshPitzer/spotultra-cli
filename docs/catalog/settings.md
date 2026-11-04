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
      visuals.yaml            the visual vocabulary of report.yaml: each key, its Power BI visual, style, field roles and options
      rules.yaml              authoring policy: the card zero-display companion, the slow-grid warning, the discovery recency gap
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

A report template is how interactive reports look and what they may contain: the theme, the visual vocabulary and the authoring rules that `check`, `report build`, `ship`, `discover` and the guide's visual list read. Templates are folders named by GUID, each with a `report-template.json` record holding its id, name, and created and modified times. `report-templates.json` names the default template by id, and every report built from the catalog uses it, so editing it changes every report. `catalog init` writes the shipped template, named `spotultra-default`, and names it the default. `modified_utc` is written at init; nothing in SpotUltra writes a template yet, so an edit by hand does not update it.

## What is coming

- A report project choosing its template by id, so several templates sit side by side and a project says which it uses. Today every project reads the default named in `report-templates.json`.
- The Power BI theme mapping, today in `core/report/theme.py`, as part of the template, so a template is complete data.
- Creating and maintaining templates and other settings with the client agent, which needs each setting to stay plain, documented YAML that `check` can validate.
