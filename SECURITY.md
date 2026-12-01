# SpotUltra CLI security policy

## Reporting a vulnerability

Use [GitHub's private vulnerability report form](https://github.com/JoshPitzer/spotultra-cli/security/advisories/new) for suspected vulnerabilities. Do not disclose credentials, tenant data, exploit details, or unpatched vulnerabilities in public issues or pull requests.

Include the affected package version or source commit, operating system, Python or Node.js version as applicable, assistant/MCP client, expected and observed behavior, potential impact, and reproduction steps using synthetic data. Identify related MCP or CLI versions when the issue crosses components.

Remove passwords, access and refresh tokens, application secrets, private keys, connection strings, account and tenant identifiers, private URLs, and customer data from attachments and logs. Share the minimum information needed to reproduce the issue. If a credential may have been exposed, revoke or rotate it through its issuer; removing it from a report or Git commit does not invalidate it.

Private vulnerability reporting must be enabled in this repository's GitHub settings at public launch. If the form is unavailable, use an existing private contact with the maintainer if you have one. Do not substitute a public issue containing sensitive details. For a privately supplied build, use the private contact who supplied it.

## Public beta versions

Public beta releases use `0.1.x`. Before the first public beta is published, reports should identify the supplied build or source commit. Once betas are published, reproduce an issue against the latest published beta when possible; a report about an older version should identify that version and whether the issue is known to affect the latest beta.

There is no guaranteed security support period, response deadline, or backport commitment for beta releases. A security correction may require upgrading to a later beta. Published advisories and release notes will identify affected versions and available corrections when applicable. Development snapshots are not released security updates.

## Related component

For an issue limited to SpotUltra MCP, use its [security policy](https://github.com/JoshPitzer/spotultra-mcp/blob/main/SECURITY.md). For an issue spanning both components, file one private report and identify both; avoid copying sensitive details into public trackers.
