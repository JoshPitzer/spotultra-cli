import dataclasses
from pathlib import Path

from ....core import library, project
from ....core.catalog import layout as catalog_layout
from ....core.catalog import roots as catalog_roots
from ....core.project import PROJECT_FILE, REPORT_FILE, is_guid
from ....errors import ProjectError
from ....exchange import instructions, layout
from .project_records import project_home, recorded_directory


def _guid(value, where: Path, key: str, what: str) -> None:
    if value is not None and not is_guid(str(value)):
        raise ProjectError(instructions.text("not_guid", where=where, key=key, value=value, what=what))


def _entries(found, where: Path, what: str) -> None:
    keys = library.spec_keys()[PROJECT_FILE]
    kind, path, guid = keys["connection_type"], keys["connection_path"], keys["connection_guid"]
    if not isinstance(found, list) or not all(isinstance(e, dict) and all(e.get(k) for k in (kind, path, guid)) for e in found):
        raise ProjectError(instructions.text("connections_invalid", where=where, key=keys["connections"], type=kind, path=path, connection=guid))
    for entry in found:
        _guid(entry[keys["connection_guid"]], where, keys["connections"], what)


def open_project(path: str | Path) -> project.Project:
    loaded = project.load(path)
    config_file = loaded.dir / PROJECT_FILE
    if not loaded.guid:
        raise ProjectError(instructions.text("no_project_key", path=config_file))
    words = layout.texts()["guid_things"]
    if not loaded.workspace:
        raise ProjectError(instructions.text("workspace_missing", path=config_file))
    keys = library.spec_keys()[PROJECT_FILE]
    _guid(loaded.guid, config_file, keys["project"], words["project"])
    _guid(loaded.workspace, config_file, keys["workspace"], words["workspace"])
    _guid(loaded.model_workspace, config_file, keys["model_workspace"], words["workspace"])
    _guid(loaded.model, config_file, keys["model"], words["model"])
    _guid(loaded.connection, config_file, keys["connection"], words["connection"])
    _entries(loaded.connections, config_file, words["connection"])
    if not loaded.report_only and loaded.path(REPORT_FILE).exists():
        raise ProjectError(
            instructions.text(
                "report_in_model",
                path=loaded.path(REPORT_FILE),
                requirement=loaded.requirement or layout.texts()["placeholders"]["requirement"],
                workspace=loaded.workspace,
            )
        )
    kind = catalog_layout.INTERACTIVE_REPORTS_DIR if loaded.report_only else catalog_layout.SEMANTIC_MODELS_DIR
    home = project_home(catalog_roots.catalog_root(), kind, loaded.guid)
    recorded = recorded_directory(home)
    if recorded is None:
        raise ProjectError(instructions.text("no_project_folder", path=config_file, project=loaded.guid, folder=home))
    if recorded.resolve() != loaded.dir:
        raise ProjectError(instructions.text("wrong_directory", path=config_file, found=loaded.dir, project=loaded.guid, recorded=recorded))
    return dataclasses.replace(loaded, kind=kind, home=home)
