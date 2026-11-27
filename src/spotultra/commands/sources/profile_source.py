from pathlib import Path

from ... import config, datafiles
from ...core import settings
from ...core.catalog import roots
from ...core.kit import request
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
        return validate.check(root, request.flat_settings(settings.discovery(root)), name)
    return proven(root, name, approved)


def proven(root: Path, connection_type: str | None, approved: bool) -> dict:
    if not connection_type:
        raise ProjectError(_texts()["needs_type"])
    if not approved:
        raise ProjectError(_texts()["needs_approval"].format(connection_type=connection_type, flag=instructions.option("approved")))
    return record.proven(root, connection_type, request.flat_settings(settings.discovery(root)))


def register(command) -> None:
    names = layout.names()
    c = command("profile-source", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[names["actions"]["check"], names["actions"]["proven"]])
    c.arg(names["arguments"]["name"], nargs="?", metavar=_texts()["subject"])
    c.arg(instructions.option("approved"), action="store_true")


def invoke(args):
    names = layout.names()["arguments"]
    return run(getattr(args, names["action"]), getattr(args, names["name"]), getattr(args, instructions.dest("approved")))
