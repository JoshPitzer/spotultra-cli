from .... import config, datafiles
from ....core.catalog import install as catalog_install
from ....core.catalog import roots as catalog_roots
from ....exchange import instructions, layout
from .presentation import report


def init(force: bool = False) -> dict:
    result = catalog_install.create(force)
    result[layout.names()["result"]["next"]] = config.data(*datafiles.MESSAGES_SETUP)["catalog"]["next_init"].format(catalog=result["catalog"])
    return result


def status() -> dict:
    return catalog_roots.status(catalog_roots.catalog_root())


def run(action: str | None, force: bool, as_json: bool = False):
    actions = layout.names()["actions"]
    if action == actions["init"]:
        return init(force)
    if action == actions["status"]:
        return status()
    return report(as_json)


def register(command) -> None:
    names = layout.names()
    c = command("catalog", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[names["actions"]["init"], names["actions"]["status"]])
    c.arg(instructions.option("force"), action="store_true")


def invoke(args):
    return run(getattr(args, layout.names()["arguments"]["action"]), getattr(args, instructions.dest("force")), getattr(args, instructions.dest("json")))
