from ... import config, datafiles
from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError
from ...exchange import instructions, layout

NAME = "data-source"


def texts() -> dict:
    return config.data(*datafiles.HELP_COMMANDS_DATA_SOURCE)


def suggestions() -> dict:
    found = texts()
    return {"kinds": found["separator"].join(found["kinds"])}


def ask() -> str:
    return str(texts()["ask"]).format(**suggestions())


def _answers(name: str, kind: str) -> tuple[str, str]:
    missing = "answers" if not (name or kind) else "name" if not name else "kind" if not kind else None
    if missing:
        raise ProjectError(str(texts()["refusals"][missing]).format(ask=ask()))
    return name, kind


def run(
    action: str | None,
    reference: str | None,
    name: str | None,
    kind: str | None,
    aliases: list[str] | None,
    about: str | None,
    file: str | list[str] | None,
    text: str | list[str] | None,
    no_connection: bool = False,
):
    files = [file] if isinstance(file, str) else file or []
    notes = [text] if isinstance(text, str) else text or []
    inputs = [("file", path) for path in files] + [("text", note) for note in notes]
    return _run(action, reference, name, kind, aliases, about, inputs, no_connection)


def _run(action, reference, name, kind, aliases, about, inputs, no_connection):
    root = catalog_roots.catalog_root()
    if action is None:
        return datasource.listing(root, catalog_roots.tenant(required=False))
    actions = layout.names()["actions"]
    if action == actions["new"]:
        result = datasource.create(root, *_answers((name or "").strip(), (kind or "").strip()), aliases, about, no_connection)
        result[layout.names()["result"]["next"]] = config.data(*datafiles.MESSAGES_REQUIREMENTS)["data_source"]["next_new"].format(name=result["name"])
        return result
    home = datasource.locate(root, reference or "")
    texts = config.data(*datafiles.MESSAGES_REQUIREMENTS)
    if not inputs:
        raise ProjectError(texts["data_source"]["needs_input"])
    with raw.intake_lock(root):
        others = {**datasource.elsewhere(root), **{texts["requirement"]["label"].format(name=h.name): h for h in requirement.homes(root)}}
        return raw.add_inputs(home, inputs, others, allow_folders=True)


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command(NAME, project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["new"], actions["add"]])
    c.arg("data_source", nargs="?", metavar="data-source", key="data-source")
    c.arg(instructions.option("name"))
    c.arg(instructions.option("kind"), words=suggestions())
    c.arg(instructions.option("no_connection"), action="store_true")
    c.arg(instructions.option("alias"), action="append")
    c.arg(instructions.option("about"))
    c.arg(instructions.long_option("file"), dest="inputs", action="append", metavar="FILE", type=lambda value: ("file", value))
    c.arg(instructions.option("text"), dest="inputs", action="append", metavar="TEXT", type=lambda value: ("text", value))


def invoke(args):
    return _run(
        getattr(args, layout.names()["arguments"]["action"]),
        args.data_source,
        getattr(args, instructions.dest("name")),
        getattr(args, instructions.dest("kind")),
        getattr(args, instructions.dest("alias")),
        getattr(args, instructions.dest("about")),
        args.inputs or [],
        getattr(args, instructions.dest("no_connection")),
    )
