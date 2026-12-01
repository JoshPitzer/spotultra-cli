# Changelog

Changes that affect using, installing or upgrading the SpotUltra CLI are recorded here, newest release first. Work awaiting release belongs under `Unreleased`; released entries use `## VERSION - YYYY-MM-DD` and match the package version. The version in source alone does not establish a published release. This log starts with the changes recorded below and does not reconstruct earlier history.

Use the applicable categories: **Added**, **Changed**, **Fixed**, **Deprecated**, **Removed** and **Breaking changes**. Include migration instructions and required MCP versions or commits when compatibility changes. For a release, identify the bundled corpus commit and summarize the resource changes users receive. See [Contributing](CONTRIBUTING.md) for the workflow.

## Unreleased

- The planned 0.1.6 beta pins bundled CLI resources to corpus commit `097d80696978515a5db96b3caac3fd89c8eb0648`. This source pin is preparation metadata, not a published release.

- Version 0.1.6 is being prepared for public beta; it has not been published. Earlier development distributions used 0.1.5 and 0.1.4.

### Added

- A read-only `mcp-discovery` metadata command and a bounded, versioned capability descriptor for explicit optional-CLI registration with MCP.

- An assistant-led package README directing users to the Try Now setup page; distribution metadata identifies the existing PolyForm Shield license and includes its required notice.

- Contributor guidance covering development setup, corpus resource ownership, offline and live verification, coordination with MCP, and distribution artifact checks.
- A changelog for CLI releases, linked with the contributor guide from the repository map and documentation index.

### Fixed

- Declare PyArrow as a runtime dependency for the shipped SQL Server schema adapter so a fresh installation can decode its Parquet replies. Python 3.10 remains supported.

- Honor standard HTTP proxy and proxy-bypass settings for CLI-to-MCP connections so assistant sandboxes can route through their approved network proxy. Direct connections remain available when no proxy applies.

- Diagnose blocked local-network access and distinguish endpoint authentication, refusal and handshake timeout failures. Keep endpoint fallback and bound only the initial connection handshake.

- Match CLI answer files and directory listings consistently across Windows, forward and mixed path separators while retaining native access paths.
- Normalize `ship --replace` through the shared replacement parser, reject duplicate replacement kinds, and honor explicit targets even when the current artifact is unchanged.
- Stage generated payloads transactionally with Windows extended paths for long local and UNC locations, including replacement and cleanup.
- Restage a recorded unsent payload before submission on resume; completed and uncertain writes retain their status and replay safeguards.
- Give each drillthrough page a stable, report-wide unique PBIR binding name.

- Windows CLI connections check the MCP process with a read-only process handle instead of `os.kill(pid, 0)`, which could fail with WinError 87 or terminate a process on Windows. Invalid PID records and failed process inspections no longer abort endpoint discovery. Windows connectivity verification remains part of release validation.
