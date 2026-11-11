# The catalog

The SpotUltra catalog is the one place on the user's machine that SpotUltra maintains for everything it is given and everything it builds. It is created once with `catalog init`, as a `spotultra-catalog` directory inside a location the user chooses, alongside whatever else is there.

## Layout

```
scaffold.json            marks the directory as a catalog: scaffold_version, created_utc, tenant_id, os (the operating system `catalog init` ran on: macos, windows or linux; capabilities that differ by operating system read it)
inventory.json           everything deployed from this catalog: workspace, model and report ids, by project
_settings/               every default the user may change; see settings.md
data-sources/            what the requirements draw on, and the connections that reach it; see data-sources.md
requirements/            what the business asked for, as received and as extracted; see requirements.md
projects/
  semantic-models/       one project per semantic model; see projects.md
  interactive-reports/   one project per report, bound to a deployed model
```

## Principles

**The location is the user's.** `catalog init` accepts a location only with `--chosen-by-user`, the agent's explicit assertion that it is the user's answer. With no location it prompts on an interactive terminal and refuses otherwise. The help text, `catalog` and every refusal tell the agent to ask the user, never to choose a location or pass one the user did not give.

**Folders are GUIDs; names live in files.** Requirements, data sources, connections, projects and report templates are folders named by id, with their friendly names inside. `_settings/` holds the single-file settings the user names, such as `naming-conventions.yaml`, and `report-templates.json`, which names the default template by id.

**Raw is never modified.** What the user hands over is stored by its sha256 and never changed. A correction is a new raw item. Content is held once in the whole catalog: `add` refuses a document already stored under any data source or requirement, naming where.

**Extraction is the one structure.** Raw items arrive in any form, so nothing is read from them mechanically. The agent extracts them into a fixed set of kinds, each item citing the raw item it came from, and `check` validates that structure. Everything downstream, from naming a project to briefing a builder, works from the extracted items.

**One data source, many connections.** A data source is a system. Several connections may reach it with different accounts and scopes, so what is known about the source is kept once under the source, and `mapping.json` lists the connections that belong to it.

**A project lives in the catalog.** `init --requirement` creates projects inside `projects/`; a project anywhere else is refused. Settings and names come from the catalog, never from the package.

**Workspace and workflow belong to a project.** They are written in the project's `spotultra.yaml`, not on the catalog.

## Resolution

A command finds its catalog by an explicit path, then `SPOTULTRA_CATALOG`, then by walking up from the current directory for a `scaffold.json` in the directory itself or in a `spotultra-catalog` beside it, then from the catalogs remembered in `~/.spotultra/catalog.json`, newest first. `catalog status` lists the others and the ones that are gone.

## The catalog's own README

`catalog init` writes a README into the catalog from `src/spotultra/data/scaffold/catalog.md`; `spotultra about` prints the same text. It explains the layout and the extracted item format to a user or agent looking at the directory.
