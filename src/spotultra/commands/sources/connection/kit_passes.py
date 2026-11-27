import json
import shlex

from .... import config
from ....core.kit import names as kit_names
from ....core.kit import request
from ....core.kit import result as kit_result
from ....errors import NeedsUser
from ....exchange import instructions, layout, runs
from . import kit_items, messages


def shortcut(work, workspace: str, lakehouse: str, connection_id: str, target: dict) -> None:
    route, arguments = kit_names.route(), layout.tools()["arguments"]
    place = route["lakehouse"]["shortcut"]
    name = place["name"].format(connection=connection_id)
    ask = runs.Ask(
        "shortcut",
        {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: place["path"], arguments["name"]: name},
        request={layout.tools()["requests"]["shortcut"]["target"]: target},
        own=route["kinds"]["lakehouse"],
        change=instructions.change("shortcut", name=name, path=place["path"], item=lakehouse),
    )
    [made] = work.round([ask])
    made.ok()


def run_pass(work, step: str, connection_id: str, workspace: str, items: dict, read: str, run_settings: dict, joins: list[dict] | None = None) -> dict:
    route, arguments, requests = kit_names.route(), layout.tools()["arguments"], layout.tools()["requests"]
    kinds = route["kinds"]
    lakehouse, notebook = items[kinds["lakehouse"]], items[kinds["notebook"]]
    kit_run = request.run_id(connection_id, step)
    body = request.body(kit_run, workspace, lakehouse, connection_id, read, run_settings, step == route["size_only_pass"], joins)
    folder = route["payloads"]["request"].format(run_id=kit_run)
    file = request.request_file(kit_run)
    asks = [
        runs.Ask(
            "write_file",
            {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: file},
            request={requests["write_file"]["payload"]: folder},
            payload=(folder, [kit_items.part(route["payloads"]["request_file"], json.dumps(body, sort_keys=True))]),
            own=kinds["lakehouse"],
            change=instructions.change("write", path=file, item=lakehouse),
        ),
        runs.Ask(
            "job",
            {arguments["workspace"]: workspace, arguments["item"]: notebook, arguments["type"]: layout.item_type(kinds["notebook"])},
            request={requests["job"]["parameters"]: {route["parameter"]: request.lakehouse_path(workspace, lakehouse, file)}},
            own=kinds["notebook"],
            change=instructions.change("job", item=notebook),
        ),
        runs.Ask(
            "read_file",
            {arguments["workspace"]: workspace, arguments["item"]: lakehouse, arguments["path"]: request.result_file(kit_run)},
            own=kinds["lakehouse"],
        ),
    ]
    answers = [answer.ok() for answer in work.round(asks)]
    return answers[-1].answer(*layout.item_place("file")) or {}


def pause(work, plan: dict, workspace: str, source: str) -> NeedsUser:
    lines, total = kit_result.plan(plan)
    keys, given = layout.texts()["instruction"], work.run.given
    then = [*instructions.again(given.argv, given.project), instructions.option("approved")]
    text = messages.texts()["kit_plan"].format(source=source, lines=config.listed(lines), total=total, then=shlex.join(then)).strip() + "\n"
    content = {keys["subject"]: work.run.subject.value, keys["workspace"]: workspace, keys["then"]: then, keys["text"]: text}
    return NeedsUser(layout.texts()["keys"]["needs_user"], content, text)
