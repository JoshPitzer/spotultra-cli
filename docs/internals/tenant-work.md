# Tenant work

SpotUltra does local development. It never signs in, never reaches the network and never looks anything up in the tenant. Everything in the tenant is done by the Spotultra MCP's `spotultra/cli` server, reached through `spotultra_gateway`, with the client LLM as the go-between: the CLI never calls the MCP and the MCP never calls the CLI. The two meet in the Spotultra MCP's data folder, `spotultra-data`.

| Folder | Written by | Holds |
|---|---|---|
| `spotultra-data/catalog/` | the CLI only | everything the CLI authors, including each subject's work folder with its run record, request files and payloads |
| `spotultra-data/downloads/cli/` | the `cli` server only | what came back from the tenant: each subject's `outcome.json` and step folders, and the latest answer about each thing at its place in the layout |
| `spotultra-data/tenant.json` | the MCP | the saved tenant, which the CLI reads |

The CLI learns where the data folder is from `settings.yaml` in its per-user folder (`~/.spotultra/` as shipped, or `SPOTULTRA_AUTH_HOME`), written when the CLI is installed through the MCP's `setup/cli` section: `mcp.data_root`. It does not search for a catalog.

## A run

A command that needs the tenant asks for steps. Each step is one tool call of the `cli` server; the steps one instruction lists are a round. Every time it is run, a command does its local work from the start, so the same files give the same builds and the same steps; the answers of a step stay unchanged in that step's folder for the life of the run. So each run of the command replays to the point it reached before and gets one round further.

- **Subject.** A project (its kind and GUID), a stored connection (its GUID) or the template preview. It chooses the work folder in the catalog and the folder in `downloads/cli`.
- **Run record.** `<work folder>/run/run.json`: the command and its arguments, the run id once a tool has created it, the `start_token` of the run's first call, every step asked for (its number, round, tool, arguments, request file, the digest of its request and payload, and whether its answer was applied), the decisions taken once, and `ship`'s stage times. A new run starts when a command run without `--run-id` is about to write its first step; it removes the work folder's `run/`, `request/` and `payload/` folders.
- **Steps.** Numbered across the whole run in the order the command asks for them. A recorded step must be asked for again with the same tool, arguments and digest, or the command refuses: the local files changed after the run started. An argument only an earlier step of the same round can give is recorded as `{"from_step": N, "value": "<key>"}`.
- **Pause.** `errors.Pause`, raised as an exception that only `cli/app.py` catches. `NeedsMcp` carries the instruction (`needs_mcp`: the subject, the run id or the start token, the steps, `wait_seconds`, the `then` command and the text); `NeedsUser` carries the request for the human's authorization (`needs_user`). Either prints and exits with code 0.
- **Reading.** Run again with `--run-id`, each step's entry in the subject's `outcome.json` decides: `completed` (read its files, apply what today's code records once, carry on), `failed` (the error is raised where the request failed), `uncertain` (stop, exit 2, ask nothing more), `running` (pause on its status tool), no entry (pause on the step).
- **Decisions.** A choice taken from local state that the answers change during the run (create or update, whether the model is unchanged, the binding and refresh recorded, how discovery profiles, the template preview's choices) is taken the first time the run reaches it and kept in the run record.

## Authorization and approval

A command about to ask for a step that changes the tenant (`deploy_item`, `bind_connections`, `refresh_model`, `delete_model`) checks that the human's authorization is recorded for its subject and the workspace in use (`authorized_utc`, `authorized_workspace`: in `project.json`, in a stored connection's record, or in the template preview's stored file). Without it the command pauses with `needs_user`; run again with `--authorized-by-user` it records the authorization. Changing an item the subject did not author (`--replace <kind>=<GUID>`, `remove-model` of another model) also needs `--approved-by-user` on the run that first asks for that step; the approval is never recorded, and an instruction's `then` never carries it. A run given it that pauses for authorization before that step is recorded keeps it in that `needs_user`'s `then`.

## Identifiers

Every service item is a GUID. A project is a GUID folder in the catalog (`projects/<kind>/<guid>/`, with `project.json` recording the directory its files are in) and its work folder is always there. `state.json` keeps each item kind's `item_id` and `workspace_id`; a deploy creates the item when its kind has none and updates that GUID when it has. When the tenant answers `item_not_found` for an item recorded as the subject's own, the CLI forgets it and asks for the command to be run again without `--run-id`.

## Where it lives

`src/spotultra/exchange/` holds the mechanism and nothing else (`runs`, `requests`, `instructions`, `outcomes`, `layout`); its data is `src/spotultra/data/exchange/`: `instructions.yaml` (every instruction and refusal text, the wait intervals, the shared option names), `tools.yaml` (the server, its tools, argument and reply names, the error codes the CLI acts on), `layout.yaml` (the `downloads/cli` layout, the work folder, the run record's keys, the tenant's member names) and `kinds.yaml` (each kind's service item type). The layout's names are held again by the `cli` server in its own configuration; both are written from one description of the layout.
