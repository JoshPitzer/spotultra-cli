from ... import config
from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError
from ...exchange import instructions, layout

MESSAGES = ("messages", "requirements.yaml")


def run(action: str | None, requirement_id: str | None, file: str | None, text: str | None):
    root = catalog_roots.catalog_root()
    if action is None:
        return requirement.listing(root)
    actions = layout.names()["actions"]
    if action == actions["new"]:
        result = requirement.create(root)
        result[layout.names()["result"]["next"]] = (
            f'add what the user handed over with `spotultra requirement add {result["requirement"]} --file <path>` or `--text "<their words>"`'
        )
        return result
    texts = config.data(*MESSAGES)["requirement"]
    if not requirement_id:
        raise ProjectError(texts["needs_id"].format(action=action))
    home = requirement.locate(root, requirement_id)
    if action == actions["add"]:
        if bool(file) == bool(text):
            raise ProjectError(texts["file_or_text"])
        others = {**datasource.elsewhere(root), **{texts["label"].format(name=h.name): h for h in requirement.homes(root)}}
        return raw.add_document(home, file, others) if file else raw.add_transcript(home, text, others)
    return requirement.check(home, root)


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command("requirement", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["new"], actions["add"], actions["check"]])
    c.arg(names["arguments"]["id"], nargs="?")
    c.arg(instructions.long_option("file"))
    c.arg(instructions.option("text"))


def invoke(args):
    arguments = layout.names()["arguments"]
    return run(
        getattr(args, arguments["action"]), getattr(args, arguments["id"]), getattr(args, instructions.dest("file")), getattr(args, instructions.dest("text"))
    )
