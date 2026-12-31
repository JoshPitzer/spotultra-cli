# Changelog

Every release is recorded here, newest first. Changes not yet released are listed under **Unreleased**.

## Unreleased

## 0.5.0 — 2026-12-31

### Changed

- The CLI reads the profiler's source files and notebook, the report templates, and the names it shares with the Spotultra MCP, straight from the installed corpus. Its package no longer carries a copy, and it is built from its own repository alone. Its guides, help and messages still ship with it.
- The corpus and the MCP are installed before the CLI. Without the corpus every command stops and says to install it.
- Needs SpotUltra corpus 0.3.0. Works with SpotUltra MCP 0.9.0.

### Removed

- The `release_adapter` profiling style, its SQL Server schema example and the PyArrow dependency. No shipped source used them. Databases, OData services and paged JSON services are profiled from source files as before.

## 0.4.0 — 2026-12-19

Bundles corpus commit `7e6721d6f22dc582f8a9c7527988f34ce5b5afbc`.

### Changed

- This beta pairs with SpotUltra MCP 0.4.0 and the updated operations corpus. It includes the new CLI operation bindings. Command syntax is unchanged.
- The GitHub release includes signed build provenance for the wheel and source archive. See [SECURITY.md](SECURITY.md) for verification instructions.

## 0.2.1 — 2026-12-13

Bundles corpus commit `491b008aeb5521ef5f70f2ce40c3c8fa97035bbd`.

### Added

- `spotultra connection remove <id>` takes a recorded connection off its data source: it deletes any temporary Discovery or Probe model the connection's work still records, then removes the connection from `data-sources/mapping.json` and deletes its catalog folder, profile included. A profiling pipeline the Fabric route created is left in place and named in the result. It needs `--authorized-by-user` unless a requirement naming the data source already holds the authorization for that workspace. Needs the matching `spotultra-corpus` help, messages and layout keys.

### Changed

- The guidance the CLI prints names the Spotultra MCP's current client tools: `spotultra_call` in place of `spotultra_gateway`, and `spotultra_search` in place of `spotultra_instructions`. Those tools come with the SpotUltra MCP release that renames them; with MCP 0.2.0 the guidance names tools it does not have. The CLI's own calls to the MCP's `spotultra/cli` server are unchanged from 0.2.0. Needs the matching `spotultra-corpus` guidance.
- `spotultra connections --tenant` and `spotultra connection` show each connection's credential type, such as OAuth2 or WorkspaceIdentity. When several connections reach a data source, the catalog's next step and the bind refusal now say to list them with their credential types and ask the user which to add, instead of naming one to choose. Needs the matching `spotultra-corpus` guidance.
- `spotultra connection discover` and `connection probe` refuse a WorkspaceIdentity connection when the target workspace has no workspace identity, before deploying anything, and name both and what to do. Before, discovery deployed a temporary model and failed at its refresh.
- When discovery or a probe fails at the service after deploying its temporary model, it deletes that model. If the delete cannot run, the error keeps the original message and says the model was left, in which workspace, and how to remove it. Before, the model was left without notice.
- The default report template's dropdown slicers allow several values with a plain click (Power BI's "Multi-select with CTRL" is off), a `list` slicer is written as that same dropdown instead of a scrolling list, and range (`between`) slicers, date and number alike, hide the slider. A catalog keeps its already installed copy of the default template, so these apply to reports built from a template installed by this version. Needs the matching `spotultra-corpus` template.

### Fixed

- A slicer default in `report.yaml` (`Table[Column] ... = Value`) is now written as the slicer's own selection, as Power BI Desktop saves it, so the value shows selected and filters the page. Before, it was written as a filter on the slicer visual: Power BI listed it under "Filters on this visual", the slicer showed only that value, unselected, and the rest of the page was not filtered. Each slicer also carries the field card Desktop saves beside it. `spotultra verify` counts defaults from the selection. Slicers kept in step across pages (a sync group) all carry the group's default, and two different defaults in one group stop the build with an error. A default on a range, before/after or relative slicer, or on a date column, is refused with an error, because `= value` cannot state a range or a date the way Power BI saves one; before, it was written as a text value. Needs the matching `spotultra-corpus` format, messages and visual data.

## 0.2.0 — 2026-12-07

Yanked from PyPI on 2026-12-13: superseded; install 0.2.1 or later.

Bundles corpus commit `a903c272ff72a107de7007fd533394753ad73f3c`.

### Breaking changes

- CLI 0.2.0 works only with SpotUltra MCP 0.2.0, and MCP 0.2.0 only with CLI 0.2.0. Before, the CLI handed the MCP each deploy payload as the item's full Power BI folder tree; it now hands a flat folder of short numbered files with a `parts.json` list, which only MCP 0.2.0 reads, and MCP 0.2.0 refuses a 0.1.x payload as `payload_invalid`. Upgrade the MCP and the CLI together.
- Builds from 0.1.x, stored as `build/<Name>.SemanticModel` and `build/<Name>.Report`, are not read by 0.2.0. Every build, `ship` and deploy writes the new `build/SemanticModel` and `build/Report` first, so no action is needed for them; the old folders are ignored and can be deleted. Run `spotultra report build` (or `ship`) once before a `spotultra verify` on its own: until a project is rebuilt, verify finds no report build and skips the visual checks. A template preview built by 0.1.x stops `report-template compare` with "build it again" until the preview is deployed again. Raw requirement and data-source documents stored under whole-hash names by 0.1.x are still read and still refuse repeats.
- Releases may now use any `0.N.x` version with N of 1 or more; the release checks and the reviewed-release verification accept it, and a new minor version's tag pattern must be added to the `pypi` publishing environment before its first publish.

### Changed

- Built semantic models and reports, and the payloads handed to SpotUltra MCP, are stored as a flat folder of short numbered files with a `parts.json` list mapping each file to its Power BI path, so stored paths no longer grow with page, visual or table names and stay within the Windows 260-character path limit without the long-paths setting. A build folder now holds `SemanticModel/` and `Report/`; the item's name is read from `parts.json`, not the folder name. A build now refuses an empty or non-text model or report name. Needs `spotultra-corpus` commit `913d3844` and a SpotUltra MCP that reads `parts.json` from the payload folder.
- Profiling request payloads use a short `request-<digest>` folder instead of repeating the connection id, and new raw requirement and data-source documents are stored under the start of their sha256 rather than the whole hash, which stays in `raw/manifest.json`. Documents already stored under whole-hash names are still read and still refuse repeats. Together these keep the CLI's deepest path under the data folder at about 120 characters. Needs `spotultra-corpus` commit `913d3844`.

## 0.1.11 — 2026-12-03

Yanked from PyPI on 2026-12-07: superseded; install 0.2.0 or later.

Bundles corpus commit `5c0164ad3f4cbe4dd1e46bf6b8f391c39e2eb78f`.

### Changed

- The default report template lays pages out by region instead of fixed slots, so a report's optional `banner:` (such as a data as-of label) shows in the footer when the report sets one, and no footer is drawn when it does not. Visuals stay two to a row; positions can shift slightly from the slotted design. Needs `spotultra-corpus` commit `5c0164ad`.
- When the agent asks where a requirement's projects are developed, it recommends the catalog or a folder outside OneDrive on Windows, because OneDrive sync makes ships fail partway through.

## 0.1.10 — 2026-12-03

Yanked from PyPI on 2026-12-03: superseded; install 0.1.11 or later.

Bundles corpus commit `aaaf959fe86fe7ca91f0b412e15c0a81a40b34bd`.

### Added

- The package declares the Python versions it supports, 3.11 to 3.15, as `Programming Language :: Python :: 3.x` classifiers, so an installer can read them from PyPI and choose a supported interpreter. Contributor CI now tests every declared version on Linux and the lowest and highest on macOS and Windows, with the test matrix built from those classifiers.

### Breaking changes

- The CLI no longer supports Python 3.10, which reached end of life in October 2026. `requires-python` is now `>=3.11`, so pip and pipx on Python 3.10 keep installing 0.1.9 and no later release. To upgrade, reinstall the CLI with pipx under a supported Python, for example `pipx reinstall --python python3.13 spotultra`.

### Fixed

- On Windows under Python 3.15, commands that name a file or folder inside the catalog, a project or the templates no longer stop with `AttributeError: 'PureWindowsPath' object has no attribute 'is_reserved'`. On Windows, every supported Python version now refuses the same names: a reserved device name such as `CON`, `NUL`, `CONIN$` or `COM¹`, also with an extension, a name that ends in a dot or a space, and a name containing a character Windows does not allow in file names, such as `?`, `<` or a control character. Before, Python 3.11 and 3.12 accepted `Sales.`, which Windows opens as the existing `Sales`. Needs the matching `spotultra-corpus` `windows_names` layout data.
- On Windows, `spotultra catalog init --data-root <folder>` could record the folder and then report that the CLI is not set up, because the settings it had just written were read from a stale cache when the file's modification time did not change.

## 0.1.9 — 2026-12-02

Yanked from PyPI on 2026-12-03: superseded; install 0.1.10 or later.

Bundles corpus commit `b8cebfb27a50c7609102c008b6b528891bd413f0`.

### Added

- `spotultra doctor [--json]` checks that the CLI is set up and can reach the running Spotultra MCP: the recorded data folder, the catalog, the tenant the MCP saved, and a local round trip to the MCP that sends nothing to the tenant. It reports each check as pass, fail or skipped with the problem to fix, and exits 1 when a check fails. It reports the package version even when run from a source checkout. It replaces the setup guidance's helper that imported `spotultra.exchange` with a synthetic run ID.
- `spotultra catalog init --data-root <folder>` records the Spotultra MCP's data folder as `mcp.data_root` in the CLI's settings file, keeping its other settings and its comments, then writes the catalog. It also handles an empty or inline `mcp` section and a multi-line `data_root` value; a settings file it cannot edit in place is rewritten without its comments. When the settings file is a symbolic link it writes the linked file and keeps the link; it refuses a link to a missing file. A failed catalog write leaves the folder recorded, and running `catalog init` again completes it. Setup no longer has to write `settings.yaml` by hand. It refuses a folder without the MCP's `catalog` folder, and a folder that `SPOTULTRA_MCP_DATA_ROOT` or a `SPOTULTRA_CONFIG` file would override. Needs the matching `spotultra-corpus` help and message resources.

### Changed

- When `SPOTULTRA_CONFIG` names a file that is missing, unreadable, not YAML or not a mapping of sections, every command stops with an error naming the file instead of ignoring it. A malformed installed `settings.yaml` gives the same kind of error instead of a traceback.
- A command run before the CLI is set up now names `spotultra catalog init --data-root <folder>` and `spotultra doctor` instead of sending Claude through `spotultra_status` and the MCP's `setup/cli` section. Needs the matching `spotultra-corpus` message.

### Fixed

- On Windows the CLI read and wrote text in the system code page (cp1252) instead of UTF-8. Shipped messages showed garbled characters, saving a report template with a character outside the code page (such as a thin space) failed, a `model.yaml` with non-Latin text was misread, the profiling notebook lost its byte-order-mark handling, and `catalog init` wrote template files with CRLF line endings and refreshed `README.md` on every run. Every text file is now read as UTF-8 (a leading byte-order mark is accepted) and written as UTF-8 with LF line endings, shipped files are copied byte for byte, and the CLI writes UTF-8 to stdout and stderr, so piped output no longer fails on such characters. Nothing changes on macOS or Linux, except that a leading byte-order mark is now accepted and `spotultra edit` drops it when it rewrites the file.
- On Windows, reading a catalog file another process may replace (the example-image manifest, report template index and records, template preview state, raw intake manifest, deployment inventory, data-source mapping, default logo, scaffold marker and profiling manifest) or the MCP's tenant file while another process replaced it could fail with a permission error, and so could replacing a catalog file another process was reading. The CLI now retries such a read or replacement a bounded number of times before reporting the error; the attempts and the pause come from the CLI's layout data. Nothing changes on macOS or Linux. Needs the matching `spotultra-corpus` layout keys.
- On Windows, every catalog lock left a hidden `.<name>.lock` file beside the output, because an open lock file cannot be deleted; the lock file is now closed before it is removed.
- On Windows, two processes taking the same catalog lock at the same moment could fail with a permission error; the lock file's placeholder byte is now written only by the process that holds the lock.
- The `init --name` help now says that with `--requirement` the default is the requirement's name and `init` refuses when it has none, and that without `--requirement` it is the `--directory` folder's name, or the project's GUID with `--in-catalog`.

## 0.1.8 — 2026-11-30

Yanked from PyPI: superseded; install 0.1.9 or later.

### Fixed

- Include the explicit copyright owner and year in the license file, replacing the appendix template fields.

## 0.1.7 — 2026-11-30

Yanked from PyPI: superseded; install 0.1.8 or later.

### Changed

- License changed to Apache 2.0, with package metadata, license text and notices included in the distribution.
