# Inactive contributor automation drafts

These files are outside GitHub's active configuration locations. They do not register a workflow or enable Dependabot. Do not move or activate them during ongoing development without coordinating with the maintainer. No test suites were run to prepare these drafts.

## Review before activation

1. Finish and review the coordinated code and corpus commits. Set a separate repository Actions variable `SPOTULTRA_CI_CORPUS_REF` to the reviewed full 40-character corpus commit SHA. Do not point contributor CI at moving corpus `main`. Review code and corpus compatibility together when updating the variable. This does not set or replace the release workflow's corpus pin.
2. Review the proposed runner/Python matrix, dependency installation, commands, run time and current known failures. The 30-minute timeout is a draft operational limit, not evidence that the suite completes within it. Validate the workflow after development stabilizes. Fork pull requests receive no repository secrets or publishing permissions; do not change the trigger to `pull_request_target` to run contributor code.
3. Move `contributor-ci.yml` into `.github/workflows/` only when suite execution is wanted. Keep it separate from the registry publishing workflow. Required checks should be selected after the workflow has run and their actual job names are visible.
4. Move `dependabot.yml` to `.github/dependabot.yml` only when dependency update pull requests and their CI are wanted. Dependency updates require normal review; these drafts do not enable auto-merge. Keep Actions references pinned to full commit SHAs when updating them.
5. At public launch, configure rules for `main` to require reviewed pull requests and successful checks, block force pushes and deletion, and define a deliberate maintainer bypass policy. Verify availability after the visibility change; do not assume today's private-repository plan exposes all settings.
6. Enable and verify private vulnerability reporting, secret scanning/push protection where available, the dependency graph and vulnerability alerts. Review first-time contributor workflow approval settings and keep default workflow tokens read-only.

Protected registry environments, trusted publishers, release tags and publication approval belong to the separate release setup. These drafts do not configure them. Issue/PR templates, CODEOWNERS, community conduct guidance and badges are optional follow-up work.

The active source-checks workflow performs static validation only. This draft remains inactive and is the separate proposal for test-suite CI.
