# Changelog

## Unreleased

### Fixed

- Match CLI answer files and directory listings consistently across Windows, forward and mixed path separators while retaining native access paths.
- Normalize `ship --replace` through the shared replacement parser, reject duplicate replacement kinds, and honor explicit targets even when the current artifact is unchanged.
- Stage generated payloads transactionally with Windows extended paths for long local and UNC locations, including replacement and cleanup.
- Restage a recorded unsent payload before submission on resume; completed and uncertain writes retain their status and replay safeguards.
- Give each drillthrough page a stable, report-wide unique PBIR binding name.

### Added

- A read-only `mcp-discovery` command and bounded, versioned capability descriptor for explicit optional-CLI registration with MCP.
