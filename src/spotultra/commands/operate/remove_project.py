import shutil
from pathlib import Path

from ...core import library, project, requirement
from ...core.catalog import inventory
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError
from ...exchange import instructions, layout, outcomes
from ..shared import session

KINDS = (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR)


def run(guid: str, force: bool = False) -> dict:
    root = catalog_roots.catalog_root()
    found = [(kind, home) for kind in KINDS if (home := session.project_home(root, kind, guid)).is_dir()]
    if not found:
        raise ProjectError(
            instructions.text("remove_project_unknown", project=guid, folders="\n".join(str(session.project_home(root, k, guid)) for k in KINDS))
        )
    [(kind, home)] = found
    folder = session.recorded_directory(home) or home
    _refuse_deployed(root, guid, folder)
    subject = layout.project_subject(kind, guid, home / project.WORK_DIR)
    _refuse_running(guid, subject)
    if kind == catalog_layout.SEMANTIC_MODELS_DIR:
        _refuse_named(root, guid)
    inside = folder.resolve() == home.resolve()
    if inside and not force:
        _refuse_authored(guid, folder)
    removed = [home]
    shutil.rmtree(home)
    if subject.downloads.is_dir():
        shutil.rmtree(subject.downloads)
        removed.append(subject.downloads)
    unregistered = [h.name for h in requirement.homes(root) if requirement.unregister_project(h, guid)]
    keys = layout.names()["result"]
    return {
        keys["removed_project"]: guid,
        keys["removed_folders"]: [str(p) for p in removed],
        **({} if inside else {keys["kept_folder"]: str(folder)}),
        **({keys["unregistered"]: unregistered} if unregistered else {}),
    }


def _refuse_deployed(root: Path, guid: str, folder: Path) -> None:
    records = layout.names()["records"]
    entries = inventory.entries_of(root, guid)
    if entries:
        items = [
            instructions.text(
                "remove_project_item", kind=e.get(catalog_layout.INVENTORY_KIND), name=e.get(catalog_layout.INVENTORY_NAME), item=e.get(records["item_id"])
            )
            for e in entries
        ]
        raise ProjectError(instructions.text("remove_project_deployed", project=guid, folder=folder, items="\n".join(items)))


def _refuse_running(guid: str, subject: layout.Subject) -> None:
    steps = (outcomes.read(subject).get(layout.names()["outcome"]["steps"])) or {}
    running = [
        instructions.text("remove_project_step", step=step, tool=outcomes.field(entry, "tool"))
        for step, entry in steps.items()
        if isinstance(entry, dict) and outcomes.status(entry) == "running"
    ]
    if running:
        raise ProjectError(instructions.text("remove_project_running", project=guid, steps="\n".join(running)))


def _refuse_named(root: Path, guid: str) -> None:
    named = library.spec_keys()[project.PROJECT_FILE]["model_project"]
    folder = root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR
    homes = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []
    reports = [h.name for h in homes if project.settings(session.recorded_directory(h) or h).get(named) == guid]
    if reports:
        raise ProjectError(instructions.text("remove_project_named", project=guid, reports="\n".join(reports)))


def _refuse_authored(guid: str, folder: Path) -> None:
    paths = layout.names()["project_paths"]
    present = [str(folder / paths[k]) for k in layout.names()["remove_project"]["authored"] if (folder / paths[k]).exists()]
    if present:
        raise ProjectError(instructions.text("remove_project_authored", project=guid, files="\n".join(present)))


def register(command) -> None:
    c = command("remove-project", project=False)
    c.arg("guid", metavar=layout.texts()["metavars"]["guid"], key="guid")
    c.arg(instructions.option("force"), action="store_true")


def invoke(args):
    return run(args.guid, getattr(args, instructions.dest("force")))
