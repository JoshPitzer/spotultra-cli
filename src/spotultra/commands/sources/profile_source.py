from ... import config, datafiles
from ...core.catalog import roots
from ...core.profiling import entries, record, validate
from ...errors import ProjectError
from ...exchange import instructions, layout


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SOURCES)["profile_source"]


def run(action: str | None, name: str | None, approved: bool = False):
    root = roots.catalog_root()
    actions = layout.names()["actions"]
    if action is None:
        return entries.listing(root)
    if action == actions["check"]:
        return validate.check(root, name)
    if not name:
        raise ProjectError(_texts()["needs_type"])
    if not approved:
        raise ProjectError(_texts()["needs_approval"].format(name=name, flag=instructions.option("approved")))
    return record.proven(root, name)


def register(command) -> None:
    names = layout.names()
    c = command("profile-source", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[names["actions"]["check"], names["actions"]["proven"]])
    c.arg(names["arguments"]["name"], nargs="?")
    c.arg(instructions.option("approved"), action="store_true")


def invoke(args):
    names = layout.names()["arguments"]
    return run(getattr(args, names["action"]), getattr(args, names["name"]), getattr(args, instructions.dest("approved")))
