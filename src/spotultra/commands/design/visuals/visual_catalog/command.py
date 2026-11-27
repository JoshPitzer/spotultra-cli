from ..... import config
from .....core.catalog import roots as catalog_roots
from .....errors import ProjectError
from .....exchange import instructions, layout
from ...templates.preview import deploy
from . import common, inspection, installation


def _actions() -> tuple[str, ...]:
    actions = layout.names()["actions"]
    return (actions["list"], actions["check"], actions["install"])


def run(action: str | None = None, component: str | None = None, slot: str | None = None) -> dict:
    check = layout.names()["actions"]["check"]
    actions = layout.names()["actions"]
    chosen = action or actions["list"]
    if slot and (chosen != actions["list"] or not component):
        raise ProjectError(common.messages()["slot_needs_id"])
    if chosen not in _actions():
        raise ProjectError(common.messages()["action"].format(actions=config.listed(_actions())))
    if component and chosen != actions["list"]:
        raise ProjectError(common.messages()["id_list_only"])
    root = catalog_roots.catalog_root()
    if chosen == actions["install"]:
        return installation.install(root)
    result = inspection.listing(root, component, validate_report=chosen == check, slot=slot)
    return {**result, **({common.keys()["listing"]["ok"]: True} if chosen == check else {})}


def register(command) -> None:
    names = layout.names()
    c = command("visual-catalog", project=False, exchange=True)
    c.arg(names["arguments"]["action"], nargs="?", choices=[*_actions(), names["actions"]["preview"]])
    c.arg(instructions.option("id"))
    c.arg(instructions.option("slot"))
    c.arg(instructions.option("workspace"))


def invoke(args):
    action = getattr(args, layout.names()["arguments"]["action"])
    if action == layout.names()["actions"]["preview"] and args.slot is None:
        return deploy.catalog_preview(args.id, getattr(args, instructions.dest("workspace")), args)
    return run(action, args.id, args.slot)
