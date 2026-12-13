## Summary

<!-- What this change does and why. Link related issues, and related pull requests in spotultra-corpus or spotultra-mcp. -->

## Checklist

See [Before you push](https://github.com/JoshPitzer/spotultra-cli/blob/main/CONTRIBUTING.md#before-you-push) in CONTRIBUTING.md.

- [ ] The diff contains only the files this change needs: no local notes, raw live responses, credentials, tokens, tenant identifiers or local paths.
- [ ] Static checks pass: `check-source-config.py`, `python-versions.py`, `check-release.py`, `release-corpus.py` and `ruff check src tests setup.py`.
- [ ] Tests pass (`pytest -n auto --dist worksteal`), or this is a documentation-only change and its links, paths and commands are checked.
- [ ] Docs are updated, and changes users will notice are under **Unreleased** in CHANGELOG.md.
- [ ] Corpus or MCP changes this needs are named, and `release-corpus.json` points to the required corpus commit.

## Verification

<!-- What was run and its result. For tenant behavior, what was verified live and what remains unverified. -->
