# SpotUltra data (shipped inside the package)

Content the SpotUltra CLI reads at run time, from this folder in the installed package or from `SPOTULTRA_DATA_ROOT` when set.

- `GUIDE.md`: the authoring guide (`spotultra guide`)
- `config/settings.yaml`: app registration, cloud endpoints, token audiences
- `library/sources/*.yaml`: source templates (`spotultra sources`)
- `library/visuals.yaml`: report visual types and their field roles
- `library/theme.yaml`: report colors, fonts and layout
- `library/rules.yaml`: which measures get a card zero-display companion (`card_zero`: suffix, count functions), when `check` warns about a slow grid (`grid_cost`: style, minimum columns and tables), and the file-write to latest-data gap above which `discover` calls the as-of date a decision (`recency`: gap_days)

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
| `connection` | `{type, path}`: the Power BI data source type the connector produces and its connection path as a format over the data source's `connectionDetails` fields (`"https://{server}{path}"`), so `ship` can bind the model to an existing connection of that type; `spotultra connections --model` prints the fields when a type has no format yet |

Add a connector by adding a file; no code change is needed. Mark it `verified: true` only after `discover`, `ship` and the connection binding have run against a live source.

## Visual registry format

`library/visuals.yaml` maps each report.yaml visual key to a Power BI visual: `visual` (PBIR visual type), `style` (`chart`, `grid` or `plain` formatting), `roles` (report.yaml key to PBIR query role), optional `options`. Add a visual type by adding an entry.
