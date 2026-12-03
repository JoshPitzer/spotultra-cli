# Contributing

How to develop, check and prepare changes to the SpotUltra CLI. Start with the [repository map](AGENTS.md) and [architecture](docs/internals/architecture.md). The [documentation index](docs/README.md) links to the catalog, commands, configuration and tenant workflow.

## Development setup

The CLI supports the Python versions declared as `Programming Language :: Python :: 3.x` classifiers in [pyproject.toml](pyproject.toml); Contributor CI tests each of them, as described in [contributor automation](docs/releasing.md#contributor-automation). A build from this checkout also needs a `spotultra-corpus` checkout containing `cli/config/settings.yaml`. By default, the two repositories are siblings:

```text
projects/
  spotultra-cli/
  spotultra-corpus/
```

For another location, set `SPOTULTRA_CLI_CORPUS_ROOT` to the corpus repository root. This is a build setting; `SPOTULTRA_DATA_ROOT` instead selects the CLI's resource folder at runtime.

Run these commands from the CLI repository root. The examples use a POSIX shell; on Windows use the virtual environment's `Scripts` directory in place of `bin`.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --editable ".[dev]"
.venv/bin/spotultra --help
```

The `dev` extra installs the development tools: pytest, Ruff, build, and the setuptools version the package build requires, which the packaging tests use to build the CLI in this environment. PyArrow is a declared runtime dependency for the shipped SQL Server schema adapter, so installing the CLI also installs it for adapter use and checks. The package's runtime dependencies and build requirements are declared in [pyproject.toml](pyproject.toml).

[setup.py](setup.py) stages the corpus's `cli/` resources into `src/spotultra/data/` during installation and builds. Repeat the editable installation after changing corpus resources so local commands and tests use the updated copy. A wheel carries those resources, and a source distribution carries the resources needed to rebuild its wheel; users of those artifacts do not need the corpus checkout to install the CLI.

## Where to make a change

| Change | Source |
| --- | --- |
| Argument parsing, command registration and output | `src/spotultra/cli/` |
| Command behavior and orchestration | `src/spotultra/commands/` |
| Catalog, model, report, profiling and validation logic | `src/spotultra/core/` |
| Communication with the running MCP | `src/spotultra/exchange/` |
| Reviewed source drivers and managed read bindings | `src/spotultra_source_adapters/` |
| Shipped guides, help, templates, rules and defaults | `cli/` in `spotultra-corpus` |
| Contributor and implementation documentation | This repository's Markdown files and `docs/` |
| Regression tests and synthetic fixtures | `tests/` |

Edit shipped resources in the corpus. `src/spotultra/data/` is an ignored staging directory that the next build replaces. When adding a resource type or directory, check that the package-data patterns in `pyproject.toml` include it and that it reaches both distribution formats.

Follow the existing module boundaries. Commands own orchestration and pass context into core logic; `exchange` owns the connection to MCP. The CLI delegates authentication and tenant operations to MCP. The architecture document and `tests/test_architecture.py` describe and check the permitted imports; update them deliberately when changing a boundary.

## Tests and checks

Start with the tests for the behavior being changed. For example, a change to the MCP client can be checked with:

```sh
.venv/bin/python -m pytest tests/test_mcp_client.py
```

Before submitting a code change, run the full offline suite and lint checks:

```sh
.venv/bin/python -m pytest -n auto --dist worksteal
.venv/bin/python -m ruff check src tests setup.py
```

The suite includes architecture checks, temporary catalogs and fake tenant responses. Some tests open local HTTP listeners; run them in an environment that permits loopback connections. For documentation-only changes, check the affected links, paths and commands; a full code test run is unnecessary.

Add a regression test when fixing behavior that could recur. Check observable results and refusals, including existing-file preservation where relevant. Keep fixtures synthetic and keep credentials, tenant-specific records and raw live responses out of the repository.

Offline tests establish behavior against fixtures. Live deployment, refresh, permissions and rendering need separate verification in an authorized tenant. Record what was exercised and its result, and identify anything that remains unverified. Follow the existing user-authorization flow for tenant changes. See [tenant work](docs/internals/tenant-work.md) and [verification](docs/internals/verification.md).

## Changes across repositories

A CLI change may need matching work in `spotultra-corpus` or `spotultra-mcp`:

- Update corpus resources when commands, validation rules, generated artifacts or agent guidance change. Follow the corpus's own contribution procedure and record its changes there.
- Coordinate changes to tool names, request and response shapes, endpoint discovery, shared file layouts and run behavior with MCP. Verify the installed CLI against the intended MCP build.
- For catalog, project or template format changes, state how existing files are handled: migration, preservation or a refusal with instructions. Cover the chosen behavior with appropriate fixtures.

Describe related commits or pull requests in the change description. Before release, record the bundled corpus commit and any required MCP version or commit in the CLI changelog. The corpus changelog records resource changes when authored; the CLI changelog describes their effect when shipped in a CLI release.

## Build and verify distribution artifacts

From a checkout with the intended corpus revision available:

```sh
.venv/bin/python -m build
```

This produces a source archive and a wheel in `dist/`. Use an empty output directory for each release candidate so old artifacts cannot be mistaken for the new build. The package metadata currently names a root `README.md`; ensure that file exists and describes the candidate before preparing a release.

Verify the artifacts as a consumer would:

1. Inspect their file lists and metadata. Check the executable entry point, license, version, Python requirement and bundled resources.
2. Install the wheel and its declared dependencies in a fresh virtual environment. Run from a directory outside the checkout with development resource overrides removed; check `spotultra --help` and `spotultra guide`.
3. Using a temporary data folder and CLI settings, run `spotultra catalog init` and `spotultra catalog status`. See [configuration](docs/reference/configuration.md) for selecting the data folder. Keep this check separate from an existing user catalog.
4. Extract the source archive elsewhere and build a wheel without either source checkout available. Check that its bundled code and resources match the original wheel.
5. Verify communication with the intended installed MCP artifact using temporary state and operations data. A local protocol check and a live tenant check establish different things; report each result separately.

Record the tools, artifact versions, corpus revision and verification results in the change description. To publish to PyPI, follow the steps in [Publish a CLI release to PyPI](docs/releasing.md#publish-a-cli-release-to-pypi). Run those checks on the files from the workflow's build-only run, not on a local build.

## Changelog and release notes

Add meaningful changes under `Unreleased` in [CHANGELOG.md](CHANGELOG.md). Use only the categories needed: **Added**, **Changed**, **Fixed**, **Deprecated**, **Removed** and **Breaking changes**. Describe the effect on commands, generated artifacts, setup or upgrades; routine internal refactors need an entry only when they affect those outcomes.

For a breaking change, state the previous behavior, the new behavior and the migration or action required. Name related MCP requirements and bundled corpus changes where relevant.

In the release commit, move the entries under `## VERSION — YYYY-MM-DD`, starting with ``Bundles corpus commit `<commit>`.``, keep the newest release first and retain an `Unreleased` section for later work. Keep the release version aligned in `pyproject.toml` and `src/spotultra/__init__.py`. Do not infer a published release from the version currently in source or invent historical release entries.

## Before you push

Complete every item before pushing to `main`. Pushing does not publish a release; publishing follows [release preparation](docs/releasing.md).

1. **Review the diff.** Run `git status` and `git diff --staged`, and stage only the files the change needs. Leave out local notes, dated reports, raw live responses, credentials, tokens, tenant identifiers and local paths.
2. **Run the static checks.** All must pass.

   ```sh
   .venv/bin/python scripts/check-source-config.py
   .venv/bin/python scripts/python-versions.py
   .venv/bin/python scripts/check-release.py
   .venv/bin/python scripts/release-corpus.py
   .venv/bin/python -m ruff check src tests setup.py
   ```

3. **Run the tests.** For a code change, run `.venv/bin/python -m pytest` as described in [Tests and checks](#tests-and-checks). For a documentation-only change, check the affected links, paths and commands instead.
4. **Update the docs and changelog.** Update the documentation the change affects, and add changes users will notice under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
5. **Coordinate the other repositories.** Guides, help text, templates and defaults change in `cli/` of `spotultra-corpus`; push that change first. When the CLI needs a newer corpus commit, update `release-corpus.json`, which the publishing workflow reads, and set the `SPOTULTRA_CI_CORPUS_REF` repository variable to the same commit (`gh variable set SPOTULTRA_CI_CORPUS_REF --body <commit>`). See [Changes across repositories](#changes-across-repositories) for MCP coordination.
6. **Push and confirm.** After pushing, confirm the Source checks and Contributor CI runs passed with `gh run list --limit 2`. If push protection blocks the push, remove the secret from the commit and rotate it through its issuer; never bypass it for a real credential.
