# Optional CLI discovery for MCP

The CLI supplies compact installation metadata for MCP registration. This command is read-only, requires neither a catalog nor sign-in, and prints JSON even without `--json`:

```sh
spotultra mcp-discovery
```

The schema 1 reply contains `package: spotultra`, the absolute `interpreter` path from `sys.executable`, and the absolute `descriptor_path` under this installed package. The interpreter path retains its virtual-environment pathname rather than resolving its symlink to a base Python installation. The command does not register itself or write MCP state.

The bundled `data/mcp-discovery.json` is schema 1 for `spotultra`. It carries the generated package `version` and one printable, single-line `capability_summary` of at most 160 characters. The whole descriptor is at most 4096 bytes. Edit its summary in `cli/mcp-discovery.json` in the corpus; package builds stamp the version from the Python distribution metadata. The source archive includes the descriptor and can rebuild it without a corpus checkout.

MCP owns selecting and registering the executable, preserving profile selection, and conditionally exposing the compact notice. An installer can use `spotultra-mcp cli register --cli-executable <absolute-cli-path>` with the same `--home` and `--config` as its active MCP installation; `cli unregister` removes that registration without removing the CLI or catalog. Those are MCP commands, not commands implemented by this package.

Registration proves the selected command ran at registration time. Cached installation metadata does not establish current catalog readiness, MCP connectivity, tenant authorization, or successful authoring. MCP can read the tiny descriptor on a fresh connection without launching the CLI. The first requested CLI operation supplies current runtime evidence. Existing conversations cannot have previously supplied instructions retracted by uninstalling or upgrading a package.

Normal in-place pipx upgrades update the versioned descriptor at the installed package location. Removing the pipx environment removes the descriptor and executable; no uninstall hook in this CLI is required. A relocated environment, a changed Python site-packages location, a manually installed CLI or another MCP profile needs explicit registration. Multiple installations must have one deliberately selected executable per MCP profile.
