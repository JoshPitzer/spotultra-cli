from pathlib import Path

from .... import config, datafiles
from ....core.catalog import install as catalog_install
from ....core.catalog import layout as catalog_layout
from ....core.catalog import roots as catalog_roots
from ....errors import ProjectError
from ....exchange import instructions, layout
from .presentation import report


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SETUP)["catalog"]


def record_data_root(value: str) -> dict:
    texts = _texts()
    folder = Path(value).expanduser().resolve()
    if not folder.is_dir():
        raise ProjectError(texts["data_root_missing"].format(path=folder))
    catalog = str(config.section(catalog_layout.MCP_SECTION)[catalog_layout.CATALOG_KEY])
    if not (folder / catalog).is_dir():
        raise ProjectError(texts["data_root_not_mcp"].format(path=folder, catalog=catalog))
    held = config.overriding(catalog_layout.MCP_SECTION, catalog_layout.DATA_ROOT_KEY)
    if held is not None and Path(held[1]).expanduser().resolve() != folder:
        raise ProjectError(texts["data_root_overridden"].format(name=held[0], current=held[1], path=folder))
    settings = config.record(catalog_layout.MCP_SECTION, catalog_layout.DATA_ROOT_KEY, str(folder))
    names = layout.names()["catalog_report"]
    return {names["data_root"]: str(folder), names["settings"]: str(settings)}


def init(force: bool = False, data_root: str | None = None) -> dict:
    recorded = record_data_root(data_root) if data_root is not None else {}
    result = {**recorded, **catalog_install.create(force)}
    result[layout.names()["result"]["next"]] = _texts()["next_init"].format(catalog=result["catalog"])
    return result


def status() -> dict:
    return catalog_roots.status(catalog_roots.catalog_root())


def run(action: str | None, force: bool, as_json: bool = False, data_root: str | None = None):
    actions = layout.names()["actions"]
    if data_root is not None and action != actions["init"]:
        raise ProjectError(_texts()["data_root_init_only"])
    if action == actions["init"]:
        return init(force, data_root)
    if action == actions["status"]:
        return status()
    return report(as_json)


def register(command) -> None:
    names = layout.names()
    c = command("catalog", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[names["actions"]["init"], names["actions"]["status"]])
    c.arg(instructions.option("force"), action="store_true")
    c.arg(instructions.option("data_root"), metavar=names["catalog_report"]["data_root_metavar"])


def invoke(args):
    return run(
        getattr(args, layout.names()["arguments"]["action"]),
        getattr(args, instructions.dest("force")),
        getattr(args, instructions.dest("json")),
        getattr(args, instructions.dest("data_root")),
    )
