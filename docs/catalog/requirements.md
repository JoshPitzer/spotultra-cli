# Requirements

A requirement is what the business needs, in the business's terms. What gets designed from it belongs to [projects](projects.md).

## Layout

```
requirements/<requirement-id>/
  requirement.json       its id, name (what the deliverable is called), creation time and the data sources it draws on; later the project placement, workspace and authorization
  raw/
    manifest.json        each raw item: sha256, file, kind (document or transcript), name, added_utc, from
    <hash>.<ext>         a document as handed over; <hash>.transcript.md holds the user's own words. <hash> is the start of the item's sha256, the whole of it only if that start is taken; manifest.json names each file
  projects.json          the semantic-model and interactive-report project ids built from it
  feedback/              created empty by `requirement new`
```

## Commands

- `requirement new --name "<name>"` creates the folder and `requirement.json`. The name is one line: what the deliverable will be called, taken from the requirement, or asked of the user when it does not say. It names the project and, through the naming convention, everything deployed from it. `--data-source <id|name|alias>` (repeatable) links a registered data source.
- `requirement add <id> --file <path>` stores a document; `--text "<words>"` stores what the user said as a transcript. Repeat or combine these options to submit several inputs in one call. Each input gets its own dated manifest entry and content hash. A batch lists added items, duplicates and failures by input position, continues after an invalid input, and exits with an error if any input failed. Retrying a batch skips content already stored.
- `requirement set <id> [--name "<name>"] [--data-source <id|name|alias>]...` changes the name or links further data sources; `init --requirement` records them as the project's name and `data_sources`.

Raw items arrive in any form and are kept as received. Nothing is read from them mechanically and nothing is extracted from them: the build reads the raw items themselves.
