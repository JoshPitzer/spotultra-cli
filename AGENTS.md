# Working on SpotUltra

This file is for agents working in this repository. Read it before changing anything.

## What we are building

SpotUltra is a command-line product that the client agent a user already has installs, through the optional `setup/cli` step of the Spotultra MCP's setup (a `.venv` in the CLI's folder with `pip install -e .`), and drives. It builds Power BI semantic models and interactive reports from a business requirement and the source system's documentation, and has them deployed, refreshed and verified in the user's tenant through the Spotultra MCP: the CLI itself never signs in or reaches the network, and when it needs the tenant it returns an instruction naming the MCP tools to call. It hands back a link to review. Everything it is given and everything it builds lives in a catalog on the user's machine. [docs/vision.md](docs/vision.md) says where this is going; [docs/README.md](docs/README.md) is the index.

The catalog is product. Its structure, what `catalog init` creates, how SpotUltra reads and maintains it, and what a user and their agent find in it ship with the package and deserve the same care as the code. The contents of any particular catalog made while testing are disposable.

## Principles that decide design questions

- There is no building outside a catalog. Every project has a folder named by its GUID in the catalog's `projects/` tree, which holds its work folder; its files are in that folder or in another directory the human chose, which the folder records. A project without its catalog folder is refused. No standalone mode, no fallback to package data at run time.
- A semantic model and an interactive report are separate projects. A model project refuses `report.yaml`; a report binds to the deployed model from its own project.
- The first build is always a prototype: confirm the deploy, the refresh and the visuals, then stop for the user's review in the Power BI service. No figures are confirmed or reconciled, no schedule is set, and the hand-back carries no numbers. Hardening comes after the design is agreed.
- Defaults the user may change are data in the catalog's `_settings/`, written from `src/spotultra/data/settings/` at `catalog init`. Adding a default is adding a file there. Nothing is hardcoded that a user should be able to change.
- Raw material is never read mechanically. Requirements and source documentation arrive in any form and are kept as received; nothing is extracted from them, and the agents read them. A requirement records only its name and the data sources it draws on. Never key behaviour on how a document happens to be formatted.
- Guidance to agents is data: the authoring guide, the catalog's next-step texts, the build briefs and the help text live under `src/spotultra/data/`. When an agent needs to be told something, say it there, once, where the agent reads it.
- SpotUltra has never been released. Change the app in place and use Git for history; do not create parallel source copies or baseline archives. A git worktree and branch assigned by this repository's lead, the session that coordinates its sub-sessions, for parallel work is not a parallel copy: work only there, commit to that branch, report only to the lead, and do not merge or push. The git coordinator merges the branch into `main` and removes the worktree; pushing happens only on the user's word. There is no versioning, migration of older catalogs or compatibility code. When the design changes, the test catalog is recreated.
- Do not overfit a remedy to the synthetic test case. Fix a defect when it would apply to any requirement and any data source; otherwise leave it.
- Image processing exists to make report templates. A screenshot of a report the user likes becomes reviewed layers (canvas, background, header, navigation, figures, slicers, chart area, controls) that later define a template's layout and theme. The client LLM decides what each region is by looking at the image; SpotUltra measures, records the regions it chooses, renders them and says what is next. SpotUltra does not read the image for it.
- Example images exercise the capability; they are not the specification of the layouts to recognize. Nothing in the code is written for one image.
- One step at a time. Propose, agree, then change. Do not bundle several concerns into one change.

## How we test

Scope verification to the changed behaviour and its consumers: the relevant existing tests, the architecture checks when imports change, and Ruff check and format on the affected files, with real exit codes checked. The full suite is not run for a targeted change.

The tests create a throwaway catalog with the real `catalog init` in a temporary directory and put every project inside it. They must never touch a real catalog and must never write into the repository.

The end-to-end evaluation is the product used the way it is meant to be used. A local catalog holds a requirement, its source documentation and a profiled connection; the agent in the Claude Code session plays the orchestrator and a fresh Opus subagent plays the builder:

1. Purge the catalog's projects (`projects/*`, the requirement's `projects.json`, `inventory.json`). The user deletes the deployed items from the workspace.
2. Run `spotultra catalog` and do exactly what `next` says. Bring its questions to the user (workspace, connection); never answer them yourself.
3. Run `init --requirement`, run `catalog` again, and give the printed Brief, verbatim and nothing else, to a fresh subagent.
4. Verify the hand-back against the catalog: two projects, names from the convention, run logs, evidence, inventory, and what `catalog` reports next.
5. Record the friction the builder reports. Fix what is general; name what is case-specific and leave it.

The builder's brief must stay minimal. Instructing the builder around a defect hides the defect.

The same minimal-brief evaluation principle applies to any subagent SpotUltra hands work to, such as processing an example image: give it the minimal prompt and watch what it does. When it writes a script of its own to measure, read or compute something the CLI should have given it, that is a defect in SpotUltra, not initiative to admire: add the capability to the command the agent was using, so the next agent gets it from the product.

## Code rules the tests enforce

- No comments or docstrings in code; no ids or service URLs in code (`tests/test_architecture.py`).
- Module imports follow the table in [docs/internals/architecture.md](docs/internals/architecture.md); a new module is added to that table and to the test.
- The code is hierarchical and modular. A command lives in the package of its capability category under `commands/`, owns its arguments and its handler, and stays small; `commands/` holds no loose modules and `cli/` knows no command's arguments. A file that gathers several responsibilities is split into a package with a declared import graph (`tests/test_architecture.py`, `tests/test_design_architecture.py`).
- Image processing is a package of small modules with an acyclic, declared dependency graph (`tests/test_design_architecture.py`); shared primitives never import their consumers.
- Ruff with the repository's configuration is the house style; the formatter is run, not argued with.
- The authoring guide has a size budget (`tests/test_init_guide.py`); when guidance grows, something else gets shorter or the budget is raised deliberately.
