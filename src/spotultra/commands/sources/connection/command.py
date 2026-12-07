import shutil
from pathlib import Path

from .... import config
from ....core import connection, datasource, raw, requirement
from ....core.catalog import layout as catalog_layout
from ....core.catalog import roots as catalog_roots
from ....core.catalog.layout import DISCOVERY_KIND, PROBE_KIND
from ....core.project import WORK_DIR, is_guid
from ....errors import ProjectError
from ....exchange import instructions, layout, runs
from ...shared import workspaces
from ...shared.publish import replacing
from ...shared.session import inputs
from . import messages, tenant_work
from .discovering import discover
from .probing import probe
from .removing import remove
from .summaries import listing


def run(args):
    root = catalog_roots.catalog_root()
    names = layout.names()
    arguments, actions = names["arguments"], names["actions"]
    action, connection_id = getattr(args, arguments["action"]), getattr(args, arguments["id"])
    if args.relationship and action != actions["discover"]:
        raise ProjectError(instructions.text("relationship_action"))
    mappings = inputs.relationships(args.relationship)
    if action is None:
        return listing(root)
    if not connection_id:
        raise ProjectError(instructions.text("connection_needs_id", action=action))
    if not is_guid(connection_id):
        raise ProjectError(
            instructions.text(
                "not_guid",
                where=args.command,
                key=layout.texts()["placeholders"]["connection_id"],
                value=connection_id,
                what=layout.texts()["guid_things"]["connection"],
            )
        )
    replace = replacing.replacements(getattr(args, instructions.dest("replace")), (PROBE_KIND, DISCOVERY_KIND))
    given = getattr(args, instructions.dest("requirement"))
    if action == actions["remove"]:
        return remove(root, connection_id, tenant_work.connection_work(root, connection_id, args, _holding(root, connection_id, given)))
    parent = _parent(root, connection_id, given) if action in (actions["discover"], actions["probe"]) else None
    work = tenant_work.connection_work(root, connection_id, args, parent)
    workspace = getattr(args, instructions.dest("workspace"))
    if parent and workspace:
        workspace = workspaces.resolve(workspace, parent, args)
    if action == actions["discover"]:
        found = discover(
            root,
            connection_id,
            getattr(args, instructions.dest("template")),
            workspace,
            getattr(args, instructions.dest("param")) or [],
            replace,
            work=work,
            source_file=getattr(args, instructions.dest("source_file")),
            refresh=getattr(args, instructions.dest("refresh")),
            relationships=mappings,
        )
        return _confirmed(found, workspace, parent)
    if action == actions["probe"]:
        return _confirmed(probe(root, connection_id, workspace, replace, work=work), workspace, parent)
    data_source = getattr(args, instructions.dest("data_source"))
    tenant = catalog_roots.tenant()
    given = datasource.locate(root, data_source).name if data_source else None
    chosen = connection.recorded_source(root, connection_id, given, tenant)
    if not chosen:
        raise ProjectError(messages.texts()["needs_data_source"])
    [listed] = work.round([runs.Ask("connections")])
    available = listed.answer(names["downloads"]["connection_list"]) or []
    found = [c for c in available if str(c.get(names["members"]["connection_id"])) == connection_id]
    if not found:
        _discard(root, connection_id)
        raise ProjectError(instructions.text("connection_not_listed", connection=connection_id))
    stored = connection.store(root, found[0], chosen, tenant)
    stored[names["result"]["next"]] = messages.texts()["next_added"].format(name=datasource.label(root, chosen), mapping=catalog_layout.MAPPING_FILE)
    return stored


def _confirmed(found: dict, workspace: str | None, parent: Path | None) -> dict:
    if parent and workspace:
        workspaces.confirmed(workspace, parent)
    return found


def _discard(root: Path, connection_id: str) -> None:
    folder = connection.home(root, connection_id)
    if (folder / connection.RECORD_FILE).is_file():
        return
    shutil.rmtree(folder / WORK_DIR, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def _naming(root: Path, connection_id: str, given: str | None) -> tuple[Path | None, list[Path], str] | None:
    record = connection.home(root, connection_id) / connection.RECORD_FILE
    if not record.is_file():
        return None
    data_source = str(raw.read_json(record).get(layout.names()["connection_record"]["data_source"]))
    found = requirement.naming(root, data_source)
    if not given:
        return (found[0] if len(found) == 1 else None), found, data_source
    chosen = requirement.find(root, given)
    if chosen not in found:
        raise ProjectError(messages.texts()["not_named"].format(requirement=chosen.name, data_source=data_source))
    return chosen, found, data_source


def _holding(root: Path, connection_id: str, given: str | None) -> Path | None:
    named = _naming(root, connection_id, given)
    return named[0] if named else None


def _parent(root: Path, connection_id: str, given: str | None) -> Path | None:
    named = _naming(root, connection_id, given)
    if named is None:
        return None
    chosen, found, data_source = named
    if chosen is not None:
        return chosen
    texts = messages.texts()
    if found:
        listed = config.listed(home.name for home in found)
        raise ProjectError(texts["several_requirements"].format(option=instructions.option("requirement"), requirements=listed))
    raise ProjectError(texts["no_requirement"].format(data_source=data_source))


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command("connection", project=False, exchange=True)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["add"], actions["probe"], actions["discover"], actions["remove"]])
    c.arg(names["arguments"]["id"], nargs="?")
    c.arg(instructions.option("data_source"))
    c.arg(instructions.option("template"))
    c.arg(instructions.option("workspace"))
    c.arg(instructions.option("requirement"))
    c.arg(instructions.option("capacity"))
    c.arg(instructions.option("param"), action="append", default=[], metavar="NAME=VALUE")
    c.arg(instructions.option("source_file"), metavar=layout.texts()["metavars"]["source_file"])
    c.arg(instructions.option("refresh"), action="store_true")
    inputs.relationship_option(c)
    c.replace()


def invoke(args):
    return run(args)
