# SpotUltra CLI security policy

## Reporting a vulnerability

Use [GitHub's private vulnerability report form](https://github.com/JoshPitzer/spotultra-cli/security/advisories/new) for suspected vulnerabilities. Do not disclose credentials, tenant data, exploit details, or unpatched vulnerabilities in public issues or pull requests.

Include the affected package version or source commit, operating system, Python or Node.js version as applicable, assistant/MCP client, expected and observed behavior, potential impact, and reproduction steps using synthetic data. Identify related MCP or CLI versions when the issue crosses components.

Remove passwords, access and refresh tokens, application secrets, private keys, connection strings, account and tenant identifiers, private URLs, and customer data from attachments and logs. Share the minimum information needed to reproduce the issue. If a credential may have been exposed, revoke or rotate it through its issuer; removing it from a report or Git commit does not invalidate it.

Private vulnerability reporting is enabled for this repository. If the form is unavailable, use an existing private contact with the maintainer if you have one. Do not substitute a public issue containing sensitive details.

## Verify a release

For releases with `provenance.intoto.jsonl`, download that file and the package from the [GitHub release](https://github.com/JoshPitzer/spotultra-cli/releases). Set `PACKAGE` to the downloaded package path and `COMMIT` to the full commit ID of the release tag. Run this in the directory containing the bundle with a current GitHub CLI.

```sh
gh attestation verify "$PACKAGE" --bundle provenance.intoto.jsonl \
  --repo JoshPitzer/spotultra-cli \
  --signer-workflow JoshPitzer/spotultra-cli/.github/workflows/publish-pypi.yml \
  --source-ref refs/heads/main --source-digest "$COMMIT" --deny-self-hosted-runners
```

A successful check ties those exact bytes to the repository build. It does not assess the safety of the code.

## Public beta versions

Public beta releases use `0.x.y` versions below 1.0. Reproduce an issue against the latest published beta when possible; a report about an older version should identify that version and whether the issue is known to affect the latest beta.

There is no guaranteed security support period, response deadline, or backport commitment for beta releases. A security correction may require upgrading to a later beta. Published advisories and release notes will identify affected versions and available corrections when applicable. Development snapshots are not released security updates.

## Related component

For an issue limited to SpotUltra MCP, use its [security policy](https://github.com/JoshPitzer/spotultra-mcp/blob/main/SECURITY.md). For an issue spanning both components, file one private report and identify both; avoid copying sensitive details into public trackers.
