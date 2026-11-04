# Requirements

A requirement is what the business needs, in the business's terms. What gets designed from it belongs to [projects](projects.md).

## Layout

```
requirements/<requirement-id>/
  raw/
    manifest.json        each raw item: sha256, file, kind (document or transcript), name, added_utc, from
    <sha256>.<ext>       a document as handed over; <sha256>.transcript.md holds the user's own words
  extracted/
    overview/            what the deliverable is: field: name, field: summary, and other high-level facts
    objectives/          what the business wants to see or decide, and why
    stakeholders/        who asked, who will use it, who signs off
    questions/           the business questions the output must answer
    definitions/         business terms and KPIs as the business defines them
    rules/               business rules, default scopes, classifications, thresholds
    constraints/         freshness, security, delivery, exclusions, out of scope
    sources/             the source systems the requirement names, linked to data sources by id
    acceptance/          how the business will judge it done
  projects.json          the semantic-model and interactive-report project ids built from it
  feedback/              stakeholder review rounds, one file per round
```

## Commands

- `requirement new` creates the folder, with an empty list in every `<kind>.yaml`.
- `requirement add <id> --file <path>` stores a document; `--text "<words>"` stores what the user said as a transcript. The hash is of the content, so the same document handed over twice is refused whatever its filename, and a requirement stated over many prompts becomes many dated transcript items.
- `requirement check <id>` validates every `extracted/<kind>/*.yaml` with `file:line:col` errors and writes `<kind>.json`, the mechanical view the rest of the catalog links to.

## Extracted items

Each `<kind>.yaml` is a list of items. Every item has a unique `id`, a `text` stating one fact, and `sources`: the raw items it came from, by `sha256` (a prefix is enough) and optionally `where` inside that item. Other keys are kept as given.

Two kinds carry links:

- `sources` items may carry `data_source`, the id of a registered data source. `check` verifies it exists. This is how a requirement names what it draws on, and what `init --requirement` records as the project's `data_sources`.
- `overview` items carry `field`. `name` is the one-line name the deliverable will be called; it names the project and, through the naming convention, everything deployed from it. `summary` is the executive summary. Any other field is a high-level fact that fits no other kind. `check` requires `field` on overview items, allows `name` and `summary` once each, and refuses `field` on every other kind.

A requirement has no name of its own apart from its overview `name`. `init --requirement` refuses to invent one, and `spotultra catalog` asks for the overview before anything else can proceed, so the name is always something the material stated or the user gave.
