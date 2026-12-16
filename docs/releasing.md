# Release SpotUltra MCP and CLI

SpotUltra MCP and CLI are installed and operated by an AI assistant. Public README files direct people to https://www.spotultra.com/try-now/; keep that entry point and do not duplicate the setup request or command sequence in these repositories. The installation guides are maintained in the `spotultra-website` repository (`web/src/try-now.njk`, `web/install.md` and `web/setup/`) and served from https://www.spotultra.com/install.md. They resolve the current npm and PyPI versions at install time, so a routine release does not change them.

## Release identities

| Component | Registry name | Workflow | GitHub environment |
| --- | --- | --- | --- |
| SpotUltra MCP | npm: `spotultra-mcp` | `publish-npm.yml` | `npm` |
| SpotUltra CLI | PyPI: `spotultra` | `publish-pypi.yml` | `pypi` |

The current published versions are the ones the registries report: `npm view spotultra-mcp version` and https://pypi.org/project/spotultra/. Each repository's `CHANGELOG.md` records what every version changed. Source edits do not publish a release. Each component stays below 1.0 during beta. A release that breaks compatibility with the other component, or with data an earlier version stored, raises the minor version (`0.1.x` to `0.2.0`), and the MCP and CLI then move to the new minor version together; any other release raises the patch version. The publishing environments permit tags of each beta minor version in use, so a new minor version needs its tag pattern added to the `npm` and `pypi` environments before its first publish. A changed distribution receives a new version; never replace already distributed bytes under a reused version.

## Publish a CLI release to PyPI

Follow these steps in order. The sections after this one explain the rules behind them. The commands run from a `spotultra-cli` checkout on `main`, with `gh` signed in to an account that can run the repository's workflows. Set the version first:

```sh
VERSION=0.1.10
```

1. **Prepare the release commit.**
   - Set `VERSION` in `version` in `pyproject.toml` and in `__version__` in `src/spotultra/__init__.py`.
   - In `CHANGELOG.md`, move the entries under **Unreleased** to `## <VERSION> — <YYYY-MM-DD>`, starting with ``Bundles corpus commit `<commit>`.`` Take the commit from `release-corpus.json`. That commit must already be pushed to `spotultra-corpus` on GitHub.
   - Complete the [Before you push](../CONTRIBUTING.md#before-you-push) checklist, commit as `Release <VERSION>`, and merge through a pull request into `main`. Confirm that `source-checks.yml` and Contributor CI passed for that commit.
2. **Build the candidate.** Start a build-only run. Leave `publish` unset and `release_tag` empty:

   ```sh
   gh workflow run publish-pypi.yml --ref main
   gh run list --workflow publish-pypi.yml --limit 1
   gh run watch <run-id>
   ```

   The build, both smoke tests and the provenance job must pass. Download the candidate into an empty folder:

   ```sh
   gh run download <run-id> -n pypi-release -D release-v$VERSION
   gh run download <run-id> -n release-provenance -D release-v$VERSION
   ```

   The folder holds the wheel, the sdist, `provenance.intoto.jsonl` and `BUILD-SOURCES.txt`. The last file records the CLI and corpus commits the run built from.
3. **Review the candidate.** Do the consumer checks in [Build and verify distribution artifacts](../CONTRIBUTING.md#build-and-verify-distribution-artifacts) on these exact files, and the review described under [Source and artifact review](#source-and-artifact-review). Do not rebuild the candidate locally. A local build gives different bytes from the ones you will publish.
4. **Write the release manifest.** The publishing run publishes only files listed in `RELEASE-MANIFEST.json` with their exact sizes and SHA-256 hashes. It also refuses a CLI commit that is not an ancestor of the commit it runs on. This command writes the manifest and `SHA256SUMS.txt` from the downloaded folder:

   ```sh
   python3 - "$VERSION" release-v$VERSION <<'EOF'
   import hashlib, json, re, sys
   from pathlib import Path
   version, folder = sys.argv[1], Path(sys.argv[2])
   commits = dict(re.findall(r"^(CLI|Corpus) commit (\w+)$", (folder / "BUILD-SOURCES.txt").read_text(), re.M))
   packages, sums = [], ""
   for kind, name in (("python_wheel", f"spotultra-{version}-py3-none-any.whl"), ("python_sdist", f"spotultra-{version}.tar.gz")):
       data = (folder / name).read_bytes()
       digest = hashlib.sha256(data).hexdigest()
       packages.append({"component": "cli", "version": version, "kind": kind, "filename": name, "bytes": len(data), "sha256": digest, "license": "Apache-2.0"})
       sums += f"{digest}  {name}\n"
   manifest = {"format_version": 1, "channel": "beta", "packages": packages, "sources": {
       "spotultra-corpus": {"repository": "JoshPitzer/spotultra-corpus", "commit": commits["Corpus"]},
       "spotultra-cli": {"repository": "JoshPitzer/spotultra-cli", "commit": commits["CLI"]}}}
   (folder / "RELEASE-MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
   (folder / "SHA256SUMS.txt").write_text(sums)
   EOF
   ```

   Run the check the publishing run makes. It should print `Reviewed artifact verified` for both files:

   ```sh
   python3 scripts/verify-reviewed-release.py --component cli --artifacts release-v$VERSION --publish-dir "$(mktemp -d)" --tag v$VERSION
   ```

5. **Create the GitHub release.** This step needs the maintainer's approval. Tag the exact commit the candidate was built from, use the changelog section as the notes, and attach the reviewed files and signed provenance:

   ```sh
   CLI_COMMIT=$(sed -n 's/^CLI commit //p' release-v$VERSION/BUILD-SOURCES.txt)
   awk -v v="$VERSION" '$0 ~ "^## " v " " {f=1; next} /^## /{f=0} f' CHANGELOG.md > release-v$VERSION-notes.md
   gh release create v$VERSION --target "$CLI_COMMIT" --prerelease \
     --title "SpotUltra CLI $VERSION beta" --notes-file release-v$VERSION-notes.md \
     release-v$VERSION/spotultra-$VERSION-py3-none-any.whl release-v$VERSION/spotultra-$VERSION.tar.gz \
     release-v$VERSION/RELEASE-MANIFEST.json release-v$VERSION/SHA256SUMS.txt release-v$VERSION/provenance.intoto.jsonl
   ```

   Creating the release does not publish anything.
6. **Publish.** This step needs the maintainer's approval. Start a publishing run for the release:

   ```sh
   gh workflow run publish-pypi.yml --ref main -f release_tag=v$VERSION -f publish=true
   ```

   Approve the `pypi` environment deployment if GitHub asks. Then watch the run until the `publish` job passes. If `main` has changed shipped files since the release commit, the run refuses. Start it with `--ref v$VERSION` instead.
7. **Verify, then withdraw superseded versions.** Confirm that PyPI serves the reviewed files. This command prints nothing when the hashes match:

   ```sh
   curl -s https://pypi.org/pypi/spotultra/$VERSION/json | python3 -c 'import json,sys; [print(u["digests"]["sha256"]+"  "+u["filename"]) for u in json.load(sys.stdin)["urls"]]' | sort | diff - <(sort release-v$VERSION/SHA256SUMS.txt)
   ```

   Then follow [After a release](#after-a-release) and [Withdraw a version](#withdraw-a-version).

## Source and artifact review

Commit the intended CLI and corpus source changes before building. The CLI build uses the exact committed corpus revision containing every referenced notebook cell, including `transport_batch.py` and `spark_datasets.py`; a dirty checkout's HEAD does not include its pending edits. The CLI records that revision in `release-corpus.json`, and the publishing workflow builds from that file alone. The optional `corpus_ref` input is only a check: the run stops if it differs from the pin. The pinned corpus commit must be on GitHub. Contributor CI uses the separate `SPOTULTRA_CI_CORPUS_REF` variable.

Review package names, versions, README copy, license and notices, dependency declarations, public source contents and archive contents before publishing. The shipped SQL Server adapter requires the declared PyArrow runtime dependency. Release verification checks its resolution on the supported Python and OS combinations, verifies the complete committed source build and runs the test suites. Static checks are not runtime acceptance.

## Publishing controls

After both smoke tests pass on a build from `main`, a separate job signs the package digests using GitHub artifact attestations. Attach the resulting `provenance.intoto.jsonl` from that same run when creating the GitHub release. The publisher verifies every package against the signed bundle, workflow, source branch and exact tagged commit before uploading. If verification fails, stop and check the build run and release assets. Never substitute a bundle from another build.

The release workflows are manually dispatched. A build-only run prepares and checks candidates; it does not publish or run test suites. A publishing run is dispatched from `main` or a release tag, with the reviewed `v0.x.y` release selected in `release_tag` and `publish` explicitly selected. The publishing environment permits `main` and beta tags. Release tags are immutable, including when a workflow needs a deployment-only repair. The run downloads the reviewed GitHub release assets, verifies their exact SHA-256 hashes and reviewed source ancestry, and publishes those same files using OIDC. Publication does not rebuild packages. Publisher jobs have `contents: read` and `id-token: write` scoped to that job. Creating a tag does not start publication or suites.

Release tags, publishing runs, package publication and changes to registry publishing permissions each require the maintainer's approval of the concrete release. Installed copies of the MCP and CLI and the live website guides are not changed as part of preparing a release.

## Registry and GitHub configuration

Both registry accounts are named `spotultra`, and the GitHub owner is `JoshPitzer`. The source repositories are `spotultra-mcp` and `spotultra-cli`.

The `npm` and `pypi` GitHub environments and both trusted publishers are configured. PyPI project `spotultra` trusts owner `JoshPitzer`, repository `spotultra-cli`, workflow filename `publish-pypi.yml` and environment `pypi`. npm package `spotultra-mcp` trusts owner `JoshPitzer`, repository `spotultra-mcp`, workflow filename `publish-npm.yml` and environment `npm`. Renaming a publishing workflow file or environment breaks this trust, so update the registry settings with that change. Publishing does not use long-lived registry tokens.

The repositories are public with private vulnerability reporting, secret scanning, push protection, Dependabot alerts and Dependabot security updates enabled. The `Protect main` ruleset blocks force pushes to and deletion of `main`. Keep these settings enabled.

Keep the Apache-2.0 package metadata, the complete Apache 2.0 license text and the copyright notices consistent. Preserve third-party licenses and attribution notices.

## Contributor automation

`source-checks.yml` runs the static source, configuration and package identity checks on pushes and pull requests. `contributor-ci.yml` (Contributor CI) builds each repository and runs its checks and test suites on pushes to `main`, pull requests and manual runs. Both are separate from publishing.

The `Programming Language :: Python :: 3.x` classifiers in `pyproject.toml` are the only list of supported Python versions; installers read them from PyPI to choose an interpreter. Contributor CI's first job runs `scripts/python-versions.py`, which refuses a gap in the declared versions or a `requires-python` other than `>=` the lowest of them, and builds the test matrix from them: every declared version on Linux, and the lowest and highest on macOS and Windows. To add or drop a Python version, change only the classifiers and `requires-python`.

Contributor CI tests against the corpus commit in the `SPOTULTRA_CI_CORPUS_REF` repository variable, never the moving corpus `main`. Set it to a full 40-character commit when the code needs a newer corpus, and review code and corpus compatibility together. It is separate from the release pin. Fork pull requests receive no repository secrets or publishing permissions; never change the trigger to `pull_request_target`. Keep default workflow tokens read-only and Actions references pinned to full commit SHAs.

`.github/dependabot.yml` opens weekly version-update pull requests for the package dependencies and GitHub Actions, alongside Dependabot security updates. Review and merge them like any other change; auto-merge is not enabled.

The `Protect main` ruleset does not require status checks: changes are pushed directly to `main`, and a required check would refuse those pushes. Confirm both workflows passed after each push, as the "Before you push" checklist in `CONTRIBUTING.md` requires.

## After a release

Verify the registry versions and the exact published artifacts. The release's `CHANGELOG.md` entry was written in the release commit. Then withdraw the versions it supersedes, as described below. A routine release needs no website change; update the guides in `spotultra-website` only when installation steps, requirements or supported platforms change.

## Withdraw a version

During beta only the latest version of each component stays installable by default. After a new release is verified, withdraw every earlier version that is not already withdrawn. Withdraw a version immediately, without waiting for a replacement, when it has a security defect, fails to install or carries incorrect license terms.

Withdraw; never delete. Unpublishing from npm or deleting a release from PyPI permanently retires that version number, breaks installs pinned to it and removes the record of what was distributed. A withdrawn version stays downloadable when requested exactly.

| Registry | How to withdraw | How to check |
| --- | --- | --- |
| npm | `npm deprecate spotultra-mcp@<version> "<reason>"`, signed in to the `spotultra` npm account with two-factor authentication | `npm view spotultra-mcp@<version> deprecated` prints the reason |
| PyPI | On pypi.org, open the `spotultra` project's **Manage** → **Releases**, choose **Options** → **Yank** on the version and enter the reason | `https://pypi.org/pypi/spotultra/json` lists the version's files with `yanked: true` and the reason |

For a superseded version, use the reason `Superseded; install <new version> or later`. For a defect, name the defect briefly and the version that corrects it. Withdrawing a version does not change the registry's `latest` version, which the installation guides read. Note each withdrawal under the withdrawn version in `CHANGELOG.md`, with the date and reason.

To reverse a mistaken withdrawal, run `npm deprecate spotultra-mcp@<version> ""` on npm, or choose **Un-yank** on PyPI.

References: [npm trusted publishing](https://docs.npmjs.com/trusted-publishers/), [PyPI trusted publishers](https://docs.pypi.org/trusted-publishers/), [npm deprecate](https://docs.npmjs.com/cli/commands/npm-deprecate), [npm unpublish policy](https://docs.npmjs.com/policies/unpublish), [PyPI yanking](https://docs.pypi.org/project-management/yanking/).
