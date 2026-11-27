import unicodedata
from pathlib import Path

from ... import config, datafiles
from ...core import requirement
from ...core.project import is_guid
from ...errors import ProjectError, ServiceError
from ...exchange import instructions, layout, runs
from .session import command_run


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SOURCES)["workspace"]


def _named(items: list[dict]) -> str:
    members = layout.tools()["workspace"]
    return config.listed(_texts()["match"].format(name=i.get(members["name"]), id=i.get(members["id"])) for i in items)


def same_name(first: str | None, second: str) -> bool:
    form = layout.tools()["workspace"]["normalization"]
    return bool(first) and unicodedata.normalize(form, first).strip().lower() == unicodedata.normalize(form, second).strip().lower()


def matches(given: str) -> list[dict]:
    tools = layout.tools()
    return runs.read("find_workspaces", {tools["arguments"]["display_name"]: given}).values.get(tools["values"]["matches"]) or []


def lookup(given: str) -> dict:
    members, keys, texts = layout.tools()["workspace"], layout.names()["workspace_lookup"], _texts()
    found = [{keys["workspace_id"]: m.get(members["id"]), keys["name"]: m.get(members["name"])} for m in matches(given)]
    if len(found) == 1:
        told = texts["found"].format(name=found[0][keys["name"]], id=found[0][keys["workspace_id"]])
    else:
        told = texts["found_several" if found else "missing"].format(name=given)
    return {keys["name"]: given, keys["exists"]: bool(found), keys["workspaces"]: found, keys["next"]: told}


def resolve(given: str, home: Path, args) -> str:
    keys, tools = layout.names()["requirement_record"], layout.tools()
    members, held = tools["workspace"], requirement.workspace(home)
    if is_guid(given):
        return given
    if same_name(held.get(keys["workspace_name"]), given):
        return str(held[keys["workspace_id"]])
    found = matches(given)
    if len(found) > 1:
        raise ProjectError(_texts()["several"].format(name=given, matches=_named(found)))
    chosen = found[0] if found else _create(given, home, args)
    requirement.set_workspace(home, str(chosen[members["name"]]), str(chosen[members["id"]]))
    return str(chosen[members["id"]])


def confirmed(workspace: str, home: Path) -> None:
    if is_guid(workspace) and requirement.workspace(home).get(layout.names()["requirement_record"]["workspace_id"]) != workspace:
        requirement.set_workspace(home, None, workspace)


def _create(name: str, home: Path, args) -> dict:
    tools, given = layout.tools(), command_run.options(args, None)
    capacity = _capacity(name, getattr(args, instructions.dest("capacity")), given.argv)
    if not given.authorized:
        on = layout.texts()["needs_workspace"]["on_capacity"].format(capacity=capacity)
        raise instructions.needs_workspace("create", instructions.authorized(instructions.again(given.argv, None)), name=name, capacity=on)
    arguments = tools["arguments"]
    made = runs.read("create_workspace", {arguments["display_name"]: name, arguments["capacity"]: capacity}).values
    if made.get(tools["values"]["created"]):
        requirement.authorize(home, str(made[tools["workspace"]["id"]]))
    return made


def _capacity(name: str, wanted: str | None, argv: list) -> str:
    tools = layout.tools()
    members, again = tools["workspace"], instructions.again(argv, None)
    try:
        listed = runs.read("capacities").values.get(tools["values"]["capacities"]) or []
    except ServiceError as e:
        raise ServiceError(_texts()["capacities_unread"].format(error=e)) from None
    active = [c for c in listed if c.get(members["state"]) == members["active"]]
    if not active:
        raise instructions.needs_workspace("no_capacity", again, name=name)
    if wanted:
        chosen = [c for c in active if wanted.casefold() in (str(c.get(members["id"])).casefold(), str(c.get(members["name"])).casefold())]
        if not chosen:
            raise ProjectError(_texts()["capacity_unknown"].format(capacity=wanted, capacities=_named(active)))
        active = chosen
    if len(active) > 1:
        option = [instructions.option("capacity"), layout.texts()["placeholders"]["capacity"]]
        raise instructions.needs_workspace("several_capacities", [*again, *option], name=name, capacities=_named(active))
    return str(active[0][members["id"]])
