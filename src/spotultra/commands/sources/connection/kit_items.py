import base64
import json
from pathlib import Path

from .... import config, datafiles
from ....core import naming, pbip
from ....core.kit import names as kit_names
from ....core.kit import notebook
from ....exchange import instructions, layout, runs
from . import kit_state, messages


def part(path: str, text: str) -> dict:
    keys = layout.names()["definition_part"]
    return {keys["path"]: path, keys["payload"]: base64.b64encode(text.encode()).decode(), keys["payload_type"]: keys["inline"]}


def notebook_parts() -> list[dict]:
    nb = kit_names.notebook()
    home = config.data_root().joinpath(*datafiles.PROFILING_KIT_FOLDER)
    cells = {p.name: p.read_text() for p in (home / nb["folders"]["cells"]).iterdir() if p.is_file()}
    data = {p.stem: json.loads(p.read_text()) for p in sorted((home / nb["folders"]["kit"]).glob("*" + nb["data_extension"]))}
    return [part(nb["part"], notebook.ipynb(cells, data))]


def _decision(known: dict, workspace: str, digest: str | None) -> dict:
    keys, records = layout.names()["decision"], layout.names()["records"]
    actions = keys["actions"]
    item = known.get(records["item_id"])
    if not item or known.get(records["workspace_id"]) != workspace:
        return {keys["action"]: actions["create"]}
    if digest is None or known.get(records["definition_sha256"]) == digest:
        return {keys["action"]: actions["keep"], keys["item"]: item}
    return {keys["action"]: actions["update"], keys["item"]: item}


def deploy(work, workspace: str, wanted: list[tuple[str, Path, str, list[dict] | None]], say) -> dict[str, str]:
    route, names = kit_names.route(), layout.names()
    keys, records, arguments, requests = names["decision"], names["records"], layout.tools()["arguments"], layout.tools()["requests"]["deploy"]
    found, asks = {}, []
    for kind, target, name, given in wanted:
        held = route["kinds"][kind]
        digest = pbip.digest(given) if given is not None else None
        chosen = work.decide(
            names["decisions"]["kit_item"].format(kind=held),
            lambda target=target, held=held, digest=digest: _decision(kit_state.item(target, held), workspace, digest),
        )
        item = chosen.get(keys["item"])
        if chosen[keys["action"]] == keys["actions"]["keep"]:
            found[held] = str(item)
            continue
        folder = route["payloads"].get(kind) if given is not None else None
        item_type = layout.item_type(held)
        ask = runs.Ask(
            "deploy",
            {arguments["workspace"]: workspace, arguments["type"]: item_type, arguments["item"]: item},
            request={requests["display_name"]: name, **({requests["payload"]: folder} if folder else {})},
            payload=(folder, given) if folder else None,
            own=held if item else None,
            change=instructions.change("update" if item else "create", type=item_type, name=name, item=item),
        )
        asks.append((target, held, name, digest, ask))
    answers = work.round([ask for *_, ask in asks]) if asks else []
    for (target, held, name, digest, ask), answer in zip(asks, answers, strict=True):
        item_id = str(answer.value("item_id"))
        recorded = {records["name"]: name, records["workspace_id"]: workspace, records["item_id"]: item_id, records["deployed_at"]: config.now()}
        if digest is not None:
            recorded[records["definition_sha256"]] = digest
        if work.apply(answer, lambda target=target, held=held, recorded=recorded: kit_state.record(target, held, **recorded)):
            say(messages.texts()["kit_deployed"].format(change=ask.change))
        found[held] = item_id
    return found


def items(root: Path, work, workspace: str, say) -> dict[str, str]:
    route = kit_names.route()
    kinds = route["kinds"]
    defined = {"notebook": notebook_parts()}
    wanted = [(kind, kit_state.path(root), naming.item(kinds[kind], root, route["name"]), defined.get(kind)) for kind in route["shared"]]
    return deploy(work, workspace, wanted, say)
