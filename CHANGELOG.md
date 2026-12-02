# Changelog

Every release is recorded here, newest first. Changes not yet released are listed under **Unreleased**.

## Unreleased

### Added

- `spotultra doctor [--json]` checks that the CLI is set up and can reach the running Spotultra MCP: the recorded data folder, the catalog, the tenant the MCP saved, and a local round trip to the MCP that sends nothing to the tenant. It reports each check as pass, fail or skipped with the problem to fix, and exits 1 when a check fails. It replaces the setup guidance's helper that imported `spotultra.exchange` with a synthetic run ID.
- `spotultra catalog init --data-root <folder>` records the Spotultra MCP's data folder as `mcp.data_root` in the CLI's settings file, keeping its other settings, then writes the catalog. Setup no longer has to write `settings.yaml` by hand. It refuses a folder without the MCP's `catalog` folder, and a folder that `SPOTULTRA_MCP_DATA_ROOT` or a `SPOTULTRA_CONFIG` file would override. Needs the matching `spotultra-corpus` help and message resources.

## 0.1.8 — 2026-11-30

### Fixed

- Include the explicit copyright owner and year in the license file, replacing the appendix template fields.

## 0.1.7 — 2026-11-30

Yanked from PyPI: superseded; install 0.1.8 or later.

### Changed

- License changed to Apache 2.0, with package metadata, license text and notices included in the distribution.
