from ... import config, datafiles
from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError
from ...exchange import instructions, layout


def run(action: str | None, requirement_id: str | None, file: str | None, text: str | None, name: str | None = None, data_sources: list[str] | None = None):
    inputs = [(kind, value) for kind, value in (("file", file), ("text", text)) if value is not None]
    return _run(action, requirement_id, inputs, name, data_sources)


def _run(action, requirement_id, inputs, name, data_sources):
    root = catalog_roots.catalog_root()
    if action is None:
        return requirement.listing(root)
    actions = layout.names()["actions"]
    texts = config.data(*datafiles.MESSAGES_REQUIREMENTS)["requirement"]
    if action == actions["new"]:
        result = requirement.create(root, name, data_sources)
        result[layout.names()["result"]["next"]] = texts["next_new"].format(requirement=result[layout.names()["requirement_record"]["requirement"]])
        return result
    if not requirement_id:
        raise ProjectError(texts["needs_id"].format(action=action))
    home = requirement.locate(root, requirement_id)
    if action == actions["set"]:
        return requirement.update(root, home, name, data_sources)
    if not inputs:
        raise ProjectError(texts["needs_input"])
    with raw.intake_lock(root):
        others = {**datasource.elsewhere(root), **{texts["label"].format(name=h.name): h for h in requirement.homes(root)}}
        return raw.add_inputs(home, inputs, others)


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command("requirement", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["new"], actions["add"], actions["set"]])
    c.arg(names["arguments"]["id"], nargs="?")
    c.arg(instructions.option("name"))
    c.arg(instructions.option("data_source"), action="append")
    c.arg(instructions.long_option("file"), dest="inputs", action="append", metavar="FILE", type=lambda value: ("file", value))
    c.arg(instructions.option("text"), dest="inputs", action="append", metavar="TEXT", type=lambda value: ("text", value))


def invoke(args):
    arguments = layout.names()["arguments"]
    return _run(
        getattr(args, arguments["action"]),
        getattr(args, arguments["id"]),
        args.inputs or [],
        getattr(args, instructions.dest("name")),
        getattr(args, instructions.dest("data_source")),
    )
