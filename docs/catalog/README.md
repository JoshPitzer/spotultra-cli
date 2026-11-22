# The catalog

The SpotUltra catalog is the one place on the user's machine that SpotUltra maintains for everything it is given and everything it builds. It is the `catalog` folder of the Spotultra MCP's data folder (`spotultra-data/catalog`): the MCP's setup creates the empty folder, and `catalog init` writes the scaffolding inside it. Nothing from the tenant is written into it by the MCP; the tenant's answers are in `spotultra-data/downloads/cli`, which the CLI only reads.

## Layout

```
scaffold.json            marks the directory as a catalog: scaffold_version, created_utc
inventory.json           everything deployed from this catalog: workspace, model and report GUIDs, by project GUID and item kind, with the item's name as a label
_settings/               every default the user may change; see settings.md
data-sources/            what the requirements draw on, and the connections that reach it; see data-sources.md
requirements/            what the business asked for, as received and as extracted; see requirements.md
projects/
  semantic-models/       one project per semantic model; see projects.md
  interactive-reports/   one project per report, bound to a deployed model
```

## Principles

**The location is the Spotultra MCP's.** The catalog is always `<data folder>/catalog`; the CLI learns the data folder from its installed settings (`mcp.data_root` in `~/.spotultra/settings.yaml`) and does not search for a catalog. A command run before the CLI is set up refuses and points to the MCP's `setup/cli` section.

**Folders are GUIDs; names live in files.** Requirements, data sources, connections, projects and report templates are folders named by id, with their friendly names inside. `_settings/` holds the single-file settings the user names, such as `naming-conventions.yaml`, and `report-templates.json`, which names the default template by id.

**Raw is never modified.** What the user hands over is stored by its sha256 and never changed. A correction is a new raw item. Content is held once in the whole catalog: `add` refuses a document already stored under any data source or requirement, naming where.

**Extraction is the one structure.** Raw items arrive in any form, so nothing is read from them mechanically. The agent extracts them into a fixed set of kinds, each item citing the raw item it came from, and `check` validates that structure. Everything downstream, from naming a project to briefing a builder, works from the extracted items.

**One data source, many connections.** A data source is a system. Several connections may reach it with different accounts and scopes, so what is known about the source is kept once under the source, and `mapping.json` lists the connections that belong to it.

**Every project has its folder in the catalog.** `init` creates `projects/<kind>/<project GUID>/` with `project.json` recording the project's GUID, kind and the directory its files are in: that folder, with `--in-catalog`, or another directory the user chose, with `--directory`. The project's work folder (`.spotultra/`) is always in the catalog folder. A project without its catalog folder, or found in a folder other than the one recorded, is refused. Settings and names come from the catalog, never from the package.

**Workspace and workflow belong to a project.** They are written in the project's `spotultra.yaml`, not on the catalog.

## Resolution

Every command uses the one catalog in the Spotultra MCP's data folder. A command finds its project as before, from `-p` or the working directory's `spotultra.yaml`, and the project's work folder from the `project` GUID that file holds.

## The catalog's own README

`catalog init` writes a README into the catalog from `src/spotultra/data/scaffold/catalog.md`; `spotultra about` prints the same text. It explains the layout and the extracted item format to a user or agent looking at the directory.
