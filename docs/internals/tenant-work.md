# Tenant work

SpotUltra does local development and never signs in. Everything in the tenant is done by the Spotultra MCP's `spotultra/cli` server, which holds the sign-in. When a command needs the tenant, the CLI calls that server's tools itself and carries on with the answers, so the client agent runs one command and gets its result.

| Folder | Written by | Holds |
|---|---|---|
| `spotultra-data/catalog/` | the CLI only | everything the CLI authors, including each subject's work folder with its run record and the payloads it deploys |
| `spotultra-data/endpoints/cli/` | the MCP | one file per running MCP process: its local endpoint, its key, its pid and when it started |
| `spotultra-data/downloads/cli/` | the `cli` server only | what came back from the tenant: the answer files each reply lists, which the CLI reads, and each subject's `outcome.json`, which it does not |
| `spotultra-data/tenant.json` | the MCP | the saved tenant, which the CLI reads |

The CLI learns where the data folder is from `settings.yaml` in its per-user folder (`~/.spotultra/` as shipped, or `SPOTULTRA_AUTH_HOME`), written when the CLI is installed through the MCP's `setup/cli` section: `mcp.data_root`. It does not search for a catalog.

## Reaching the MCP

The MCP opens a loopback endpoint for the CLI when it starts and writes `endpoints/cli/<pid>.json`, readable only by the user. `exchange/endpoint.py` lists the files whose process is alive, newest first, with the process a resumed run started with put first. `exchange/client.py` is a small MCP client over Streamable HTTP: it sends `initialize`, then `tools/call`, with `Authorization: Bearer <key>`, and reads the tool's reply from the result's text content, whether the answer comes as JSON or as an event stream. An endpoint that refuses the key (`denied`) or cannot be reached is passed over for the next one. When none answers, the command stops and says that no running Spotultra MCP was found: the client starts the MCP, so the agent makes sure it is connected and calls `spotultra_status`.

A tool's small request (the queries, the bindings, the refresh's `full_tables`, the deploy's display name) is passed as its arguments. What can be large stays on disk and is streamed: a deploy's definition is written to `<work folder>/payload/<name>/` and `deploy_item` names that folder as `payload`, and each reply lists the absolute paths of its answer files in `files`. The CLI finds an answer by its path inside the step folder (`model/properties.json`, `queries/verify/measures/001.json`, `list.json`) at the end of a listed path; each file is the answer record: `answer`, or `error` with `error_code`, and `seconds` when timed. Neither side sets a size limit.

## A run

A command that needs the tenant asks for steps. Each step is one tool call; the steps asked for together are a round, and the CLI sends them in order, each once its earlier ones have answered.

- **Subject.** A project (its kind and GUID), a stored connection (its GUID) or the template preview. It chooses the work folder in the catalog and is passed with every call.
- **Run record.** `<work folder>/run/run.json` (a new run also clears `<work folder>/payload/`): the command and its arguments, the run id once the server has made it, the `start_token` of the run's first call, the MCP process the run uses, whether the run finished, every step asked for (its number, round, tool, arguments, the digest of its request and payload, whether it has settled and whether its answer was applied), the decisions taken once, and `ship`'s stage times.
- **A step.** The CLI writes the step into the run record, then calls the tool with `subject`, `step`, and the run id, or the `start_token` while the run has no id yet. A tool that changes the tenant replies `running` at once and carries the work in the server; the CLI then calls its status tool with `hold_seconds`, which answers as soon as the step leaves `running`, until it does. `completed` is read and the command carries on; `failed` raises where the request failed; `uncertain` stops with exit code 2 and asks nothing more. When the server's `error` carries `details` (the service's HTTP status, error code and body and its request ids, already redacted), the refusal prints them under the message and the run record keeps them on the step (`details`); without them nothing changes.
- **Finishing.** A command that ends, with a result or an error, marks its run finished. A `needs_user` pause leaves it open.
- **Resuming.** A command that was cut off (the agent's shell timed out during a long refresh, say) leaves its run open. Run again with the same arguments, it does its local work from the start, so the same files give the same steps, and asks the server how each recorded step stands instead of sending it again; a step the server never received is sent then. A first reply that was lost is recovered through the `start_token`: the call is sent again with it, and the server replies `step_already_done` with the run id. A new run on a subject whose earlier run still has steps running waits for them first (`run_in_progress`).
- **Changed files.** When a resumed run's steps differ from the recorded ones, the local files changed after it was cut off: the CLI closes that run and runs the command once more as a new run.
- **A lost run.** When the server no longer knows a resumed run (`run_unknown`, for example after `downloads/cli` was cleared), the CLI starts a new run only when every change the old run sent has its result recorded here; otherwise it stops as uncertain (exit 2), because a change it cannot account for may already have been made.
- **Decisions.** A choice taken from local state that the answers change during the run (create or update, whether the model is unchanged, the binding and refresh recorded, how discovery profiles, the template preview's choices) is taken the first time the run reaches it and kept in the run record.

## Authorization and approval

A command about to ask for a step that changes the tenant (`deploy_item`, `bind_connections`, `refresh_model`, `delete_model`) checks that the human's authorization is recorded for the workspace in use: for a project of a requirement, on the requirement (`authorized_workspaces` in `requirement.json`), so one authorization covers every project the requirement calls for and can be given before development starts with `init --authorized-by-user`; otherwise for its subject (`authorized_utc`, `authorized_workspace`: in `project.json` or in the template preview's stored file). A connection's probe and discover use the requirement that names its data source. Without it the command pauses with `needs_user` (`errors.Pause`, caught only by `cli/app.py`, which prints it and exits 0); run again with `--authorized-by-user` it records the authorization. Changing an item the subject did not author (`--replace <kind>=<GUID>`, `remove-model` of another model) also needs `--approved-by-user` on the command that asks for that step; the approval is never recorded, and a `then` command carries it only when the command that paused was given it.

## Identifiers

Every service item is a GUID. A project is a GUID folder in the catalog (`projects/<kind>/<guid>/`, with `project.json` recording the directory its files are in) and its work folder is always there. `state.json` keeps each item kind's `item_id` and `workspace_id`; a deploy creates the item when its kind has none and updates that GUID when it has. When the tenant answers `item_not_found` for an item recorded as the subject's own, the CLI forgets it and asks for the command to be run again, which creates the item.

## Where it lives

`src/spotultra/exchange/` holds the mechanism and nothing else (`runs`, `client`, `endpoint`, `requests`, `instructions`, `outcomes`, `layout`); its data is `src/spotultra/data/exchange/`: `instructions.yaml` (every instruction and refusal text, the wait intervals, the shared option names), `tools.yaml` (the server, its tools, argument, control and reply names, the error codes the CLI acts on, the status hold, and the MCP protocol names the client uses), `layout.yaml` (the endpoint files, the work folder, the run record's keys, the answer paths, the tenant's member names) and `kinds.yaml` (each kind's service item type).
