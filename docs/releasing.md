# Prepare a SpotUltra public beta release

SpotUltra MCP and CLI are set up and operated by the user's AI assistant. Public README files direct people to https://www.spotultra.com/try-now/. Preserve that entry point; do not duplicate the setup prompt or command sequence here. The setup request and installation guides live in the `spotultra-website` repository (`web/src/try-now.njk`, `web/install.md` and `web/setup/`) and are served from https://www.spotultra.com/install.md. They resolve the current npm and PyPI versions at install time, so a routine release does not change them.

## Release identities

| Component | Registry name | Workflow | GitHub environment |
| --- | --- | --- | --- |
| SpotUltra MCP | npm: `spotultra-mcp` | `publish-npm.yml` | `npm` |
| SpotUltra CLI | PyPI: `spotultra` | `publish-pypi.yml` | `pypi` |

The current published versions are the ones the registries report: `npm view spotultra-mcp version` and https://pypi.org/project/spotultra/. Each repository's `CHANGELOG.md` records what every version changed. Later source edits do not publish a new release. Each component increments independently within `0.1.x` during beta. A changed distribution must receive a new version; do not replace already distributed bytes under a reused version.

## Source and artifact review

Before publication, select and commit the intended CLI and corpus source changes. The CLI build must use the exact committed corpus revision containing all referenced notebook cells, including `transport_batch.py` and `spark_datasets.py`. Do not select a dirty checkout's HEAD as if it included pending edits. The CLI commits its exact source in `release-corpus.json`. The publishing workflow reads that file; an optional `corpus_ref` input or `SPOTULTRA_RELEASE_CORPUS_REF` variable must match it. Change the committed pin deliberately when coordinating a later release. The selected corpus commit must be accessible on GitHub. The contributor CI draft uses a separate `SPOTULTRA_CI_CORPUS_REF`.

Review package names, versions, README copy, license/notices, dependency declarations, public source contents and archive contents with the user. The shipped SQL Server adapter requires the declared PyArrow runtime dependency. Later release verification must check its resolution on the supported Python/OS combinations and verify the complete committed source build. During active development, do not run test suites, trigger suite workflows, or represent static checks as runtime acceptance.

The intentional corpus root README deletion stays deleted. Its contributor map refers to the existing format and contribution documentation instead.

## Publishing controls

The release workflows are manually dispatched. A build-only run prepares and checks candidates; it does not publish or run test suites. A publishing run is manually dispatched from main or a release tag, with the reviewed `v0.1.*` release selected in `release_tag` and `publish` explicitly selected. The publishing environment permits main and beta tags. Immutable release tags remain unchanged when deployment-only workflow repairs are needed. It downloads the reviewed GitHub release assets, verifies their exact SHA-256 hashes and reviewed source ancestry, and publishes those same files using OIDC. Publication does not rebuild packages. Publisher jobs have `contents: read` and `id-token: write` scoped to that job. Tag creation alone does not start publication or suites.

Do not push release tags, dispatch a publishing run, publish packages, change repository visibility, or change registry publishing permissions before the user reviews the concrete release and approves those actions. Leave locally installed MCP/CLI and the live website guides unchanged while preparing source.

## Registry and GitHub configuration

Both registry accounts are named `spotultra`; the GitHub owner is `JoshPitzer`. The intended source repositories are `spotultra-mcp` and `spotultra-cli`. Repository metadata links remain because the user intends to make these repositories public at deployment; leave visibility unchanged during preparation.

Prepare the named GitHub environments before the approved release. For PyPI, the pending GitHub publisher for project `spotultra` uses owner `JoshPitzer`, repository `spotultra-cli`, workflow filename `publish-pypi.yml` and environment `pypi`. It can be configured before the first upload; it does not reserve the package name or publish anything by itself.

npm's documented trusted-publisher configuration is under an existing package's settings. Coordinate the first approved package upload with the maintainer's npm CLI login, then configure `spotultra-mcp` to trust owner `JoshPitzer`, repository `spotultra-mcp`, workflow filename `publish-npm.yml` and environment `npm`. Browser login and CLI login are separate. Do not publish a placeholder package or request a long-lived token merely to finish preparation.

At the approved visibility change, verify private vulnerability reporting and its form, available secret-scanning/push-protection controls, dependency alerts and branch protections. Do not claim those external settings are configured merely because policies exist in source. Keep the Apache-2.0 package metadata, complete Apache 2.0 license text and copyright notices consistent. Preserve third-party licenses and attribution notices.

## Contributor automation

The active `source-checks.yml` workflow runs static source/configuration and package identity checks on pushes and pull requests. It does not execute test suites or build packages. Contributor test-suite CI and Dependabot drafts remain under `.github/ci-drafts/`, outside active GitHub paths. Do not activate them while suite execution is deferred. Review their matrices and commands before activation; configure required checks after the real job names exist. These workflows are separate from publishing.

## After an approved deployment

Verify the registry versions and exact published artifacts, and add the release to `CHANGELOG.md`. The website guides need no change for a routine release; update them in `spotultra-website` only when installation steps, requirements or supported platforms change. Azure testing storage is no longer a release target. Do not relabel the release as a Windows pilot or add machine-specific setup defaults.

References: [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/), [PyPI pending publishers](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/).
