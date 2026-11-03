# Commands

| Command | Does |
|---|---|
| `guide [model\|report\|review\|hardening]` | Print the authoring guide; with `-p`, the guide for the project's current step (model, report, then the prototype review or the production hardening steps); or one section |
| `workflow [prototype\|production]` | Print the project's workflow and current step; with a name, write `workflow:` into spotultra.yaml (`production` prints the hardening steps) |
| `init --template <t> --param K=V --workspace <ws> [--connection <c>] [--name <n>] [--force] [--workflow prototype\|production]` | Model project: write spotultra.yaml, print the template's `table_m` and same-named workspace items; `--connection` picks one when several match, `--name` names the Discovery model and evidence (default: folder name), `--force` overwrites spotultra.yaml, `--workflow` defaults to prototype |
| `init --model <name> [--model-workspace <ws>] --workspace <ws>` | Report project: write spotultra.yaml referencing a deployed semantic model; no model.yaml or checks.yaml belongs in it |
| `sources [<name>]` | List source templates and their parameters, or print one (its `list_m`, `table_m` and `freshness_m`) |
| `auth login [--device-code]` / `status` / `logout` | Entra sign-in |
| `discover [--replace]` | Profile the project's source into `profile.md` and write a `model.yaml` draft (typed columns, relationships, Date and freshness tables; `.spotultra/discovery/model.draft.yaml` when model.yaml exists) |
| `check` | Offline: resolve every reference in model.yaml, checks.yaml and report.yaml; in a report project reads the deployed model live |
| `model build` | `model.yaml` to `build/<Name>.SemanticModel` |
| `model deploy [--no-refresh] [--replace]` | Build, deploy, bind data sources to existing connections, refresh |
| `report build` | `report.yaml` to `build/<Name>.Report` |
| `report deploy [--replace]` | Build bound to the deployed model, deploy |
| `deploy [--replace]` | Model deploy and refresh, then report deploy |
| `ship [--from model\|report\|verify] [--until model\|report\|verify] [--refresh] [--rebind] [--force] [--replace]` | Check, deploy model, run checks, deploy report, verify, write `.spotultra/evidence` and `remediation.json`; `--refresh` and `--rebind` act even when the model is unchanged, `--force` redeploys unchanged model and report; a stopped stage exits 1 |
| `evidence` | Rewrite `.spotultra/evidence` from the last run |
| `connections [--model]` | List shared connections, or show how a model's data sources match them |
| `refresh [--model]` | Refresh and wait |
| `inspect [--model] [--full]` | Binding, data sources, refresh history, schedule; `--full` prints the raw service payloads |
| `schedule --timezone <id> [--time HH:30] [--days ...] [--model]` | Set the refresh schedule (default 06:30, Monday to Friday) |
| `remove-model --model <name-or-id>` | Delete the named semantic model |
| `query "<DAX>" [--model] [--max-rows]` | Run DAX; a rejected `INFO.*` query says the functions are unavailable and suggests `inspect` or `SUMMARIZECOLUMNS`; a rejected query on the Discovery model lists its profile tables and points at `profile.md` or the deployed model |
| `verify [--no-report]` | Calculated columns, measures, visuals, checks; reports `column_errors` and `measure_errors`; a check returning BLANK compares as 0 against a numeric `expect` and as "" against text, with `detail: got: BLANK`; `column`/`in`, `column`/`between` and `dax`/`by` checks report the offending values or groups in `detail` |
| `dictionary` | Write `dictionary.md`: visible tables, columns, measures and relationships with descriptions; in a report project it reads the deployed model (four `INFO.VIEW` DAX queries) |
| `edit [-f <edits.yaml>] [--op <operation>]` | Apply operations to `model.yaml` (renames rewrite every reference); validate; write only a valid result; `edit -h` lists the operations |
| `extract <file-or-folder> --workspace <ws> -o <out> [--parallel N] [--keep] [--force]` | Publish each `.pbix` (a folder is searched recursively; `--parallel` files at once, default 4) to the workspace, write `<out>/<name>/<name>.Report` (in the format the service stores it: PBIR or PBIR-Legacy) and `<name>.SemanticModel` (TMDL), record each source in `<out>/mapping.json`, then delete the published items; prints one line per file and the counts, with every detail in the mapping; conversions whose source is unchanged are skipped; needs no project |
| `summarize <out>` | Rewrite `<out>/<name>/summary.md` for every conversion in `<out>/mapping.json` (tables, relationships, columns, measures with DAX, Power Query, pages with each visual's bound fields) and `<out>/index.md`; offline; `extract` runs it after converting |

Workflows (`workflow:` in spotultra.yaml, default `prototype`): a prototype project builds, deploys, binds and refreshes the model and report and stops for the user's review; `checks.yaml` is optional, `ship` ends with a `next` line telling the agent to stop and hand over the URL and ids, and the evidence README says the run is not hardened. A `production` project (from `init --workflow production`, or `spotultra workflow production` on an agreed prototype) adds the checks, reconciliation and schedule: `check` warns when checks.yaml is missing, and `guide -p .` prints the hardening steps once the model and report are shipped.

`check` also rejects a DAX `VAR` named after a DAX function or reserved word (the engine reports those only at deploy), accepts `'Table Name'[Column]` in `relationships`, warns when `checks.yaml` holds more than 60 checks, and warns about a table or matrix with no measure whose columns reach the `rules.yaml` `grid_cost` thresholds (such visuals took over 100 s per query). Count measures get a hidden `(card)` companion that cards bind to, so a blank count shows as 0 without `COALESCE`.

`schedule` takes no default time zone: pass the Power BI Windows time-zone id the requirement names. `init` prints `same-named workspace items: none` when the workspace check found nothing. `verify` and `ship` add `visuals.empty_means` whenever a visual came back empty, saying that an empty visual is not a failure, and `visuals.slow` with `slow_means` for every visual whose query took 10 s or more, since readers wait as long. Their `visuals.queried` count covers data visuals only: slicers, titles, banners and text boxes are built but not queried, so `report.visuals` is larger. A `column` + `in` check counts BLANK as a value unless it sets `blank: true`.

Report projects (`model:` in spotultra.yaml): `check` reads the deployed model live, `ship` runs the report and verify stages only (visuals), the report's name defaults to the project name, `guide -p .` omits the model.yaml and checks.yaml sections and appends `GUIDE-report.md`, and `model`, `deploy`, `discover`, `edit`, `refresh`, `schedule`, `remove-model`, `ship --until model`, `--refresh` and `--rebind` are refused with the model's location.

All accept `--json` and `-p <folder>` (commands that need no project ignore it). `--replace` overwrites a same-named workspace item this project did not deploy. Every project command except `guide` is appended to `.spotultra/runlog.jsonl`. In a report project, `evidence/binding.json` records the referenced model instead of data source bindings, and `dictionary.md` omits the format column because the service's INFO.VIEW does not return format strings. Exit code 2 means an expected error with an actionable message.

`ship` writes `remediation.json` (work folder and evidence) listing every failure with `kind` (refresh, column, measure, check, check-error, visual), `ref` and `detail`; failed checks also carry their `source`. Every check in `checks.yaml` must carry `source` (documentation, structural or requirement).

`ship` returns check results once: when its checks stage runs, `verify.checks_ref` points to `#/checks`. Runs starting after that stage retain `verify.checks`. Full per-check results remain in the evidence `verify.json`.
