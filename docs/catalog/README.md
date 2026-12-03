# The catalog

The SpotUltra catalog is the one place on the user's machine that SpotUltra maintains for everything it is given and everything it builds. It is the `catalog` folder of the Spotultra MCP's data folder (`spotultra-data/catalog`): the MCP's setup creates the empty folder, and `catalog init` writes the scaffolding inside it. Nothing from the tenant is written into it by the MCP; the tenant's answers are in `spotultra-data/downloads/cli`, which the CLI only reads.

## Layout

```
README.md                what the catalog is, written from the package at `catalog init`
scaffold.json            marks the directory as a catalog: scaffold_version, created_utc
inventory.json           everything deployed from this catalog: workspace, model and report GUIDs, by project GUID and item kind, with the item's name as a label
_settings/               every default the user may change; see settings.md
capabilities/            shared authoring capabilities by artifact type: interactive-reports/visual-authoring/
profiling/               how each kind of source is profiled: README.md, shipped/ and user/, each with source files and a manifest.json
data-sources/            what the requirements draw on, and the connections that reach it; see data-sources.md
requirements/            what the business asked for, as received; see requirements.md
projects/
  semantic-models/       one project per semantic model; see projects.md
  interactive-reports/   one project per report, bound to a deployed model
```

## Principles

**The location is the Spotultra MCP's.** The catalog is always `<data folder>/catalog`; the CLI learns the data folder from its installed settings (`mcp.data_root` in `~/.spotultra/settings.yaml`, recorded by `spotultra catalog init --data-root <folder>`) and does not search for a catalog. A command run before the CLI is set up refuses and names that command; `spotultra doctor` checks the setup.

**Folders are GUIDs; names live in files.** Requirements, data sources, connections, projects and report templates are folders named by id, with their friendly names inside. `_settings/` holds the single-file settings the user names, such as `naming-conventions.yaml`, while the data folder’s `_templates/interactive-reports/report-templates.json` names the default report template by id.

**Raw is never modified.** What the user hands over is stored by its sha256 and never changed. A correction is a new raw item. Content is held once in the whole catalog: `add` refuses a document already stored under any data source or requirement, naming where.

**Raw is read by the agent, never mechanically.** Raw items arrive in any form. Nothing is extracted from them: a requirement records only its name and the data sources it draws on, in `requirement.json`, and the builder reads the raw items themselves.

**One data source, many connections.** A data source is a system. Several connections may reach it with different accounts and scopes, so what is known about the source is kept once under the source, and `mapping.json` lists the connections that belong to it.

**Every project has its folder in the catalog.** `init` creates `projects/<kind>/<project GUID>/` with `project.json` recording the project's GUID, kind and the directory its files are in: that folder, with `--in-catalog`, or another directory the user chose, with `--directory` (for a requirement's project, `<folder>/<kind>/<name>/`, and the requirement keeps the choice for its later projects). The project's work folder (`.spotultra/`) is always in the catalog folder. A project without its catalog folder, or found in a folder other than the one recorded, is refused. Settings and names come from the catalog, never from the package.

**Profiling source files are data in the catalog.** `profiling/` holds one JSON source file per kind of source, with the questions asked of it in its own language, and a `manifest.json` per set naming, for each Fabric connection type, its source file, the Copy step's source object (`slot`) and `proven`, which is recorded only there and is false for every shipped entry. `catalog init` writes `README.md` and `shipped/` from `src/spotultra/data/profiling/` and an empty `user/manifest.json`; run again, and with `--force`, it rewrites `README.md` and `shipped/` and never touches `user/`; `connection discover` refuses a catalog whose copy differs, naming each file and `catalog init`. A source file may `extend` another, looked up in `user/` and then `shipped/`, and for one connection type a user entry wins over a shipped one. A user's client LLM adds a kind of source by following `profiling/README.md`; `profile-source check` validates it against the rules in `src/spotultra/data/catalog/profiling.yaml` and prints its questions for a made-up table, and only `profile-source proven --approved-by-user`, after the user accepts its results, marks it proven. An entry for files and tables Fabric reads where they are holds `files` in place of `source` and `slot`: path patterns of the connection, each with the `read` address or the `shortcut` target. Every entry names a `structure`, defined in a manifest's `structures` (a user one is named unlike every shipped one): the content folders a stored profile of that kind of source holds, each a kind of fact the profiling kit keeps (`kit/store.json`); `profile-source check` refuses a structure no manifest defines, an empty one, one that shares a shipped structure's name, and a kind the kit does not keep. `profiling/.spotultra/state.json` records the one profiling workspace's lakehouse and notebook and the human's authorization for it. The lakehouse keeps one profile per connection under `Files/profiles/` ([Discovery](../internals/discovery.md)). The CLI reads these files from the catalog only.

**Workspace and workflow belong to a project.** They are written in the project's `spotultra.yaml`, not on the catalog.

## Resolution

Every command uses the one catalog in the Spotultra MCP's data folder. A command finds its project as before, from `-p` or the working directory's `spotultra.yaml`, and the project's work folder from the `project` GUID that file holds.

## The catalog's own README

`catalog init` writes a README into the catalog from `src/spotultra/data/scaffold/catalog.md`; `spotultra about` prints the same text. It explains the layout to a user or agent looking at the directory.

The catalog groups shared authoring capabilities by artifact type. `capabilities/interactive-reports/visual-authoring/` holds the native visual definitions read by templates, examples, previews and `visual-catalog`. `catalog init` migrates definitions from the former `_settings/visual-authoring/` directory and installs missing defaults; `visual-catalog install` restores shipped definitions at the new location.
