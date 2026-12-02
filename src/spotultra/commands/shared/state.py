import json
from pathlib import Path

from ... import config, datafiles, textfiles
from ...core import storage
from ...core.catalog import inventory as catalog_inventory
from ...core.catalog import roots as catalog_roots
from ...core.project import Project
from ...errors import ProjectError
from ...exchange import layout


def record_path(project: Project) -> Path:
    return project.work / layout.names()["records"]["file"]


def read(project: Project) -> dict:
    path = record_path(project)
    if not path.exists():
        return {}
    try:
        data = json.loads(textfiles.read(path))
    except ValueError as e:
        raise ProjectError(config.data(*datafiles.MESSAGES_SHARED)["state"]["not_json"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise ProjectError(config.data(*datafiles.MESSAGES_SHARED)["state"]["not_object"].format(path=path))
    return data


def item(project: Project, kind: str) -> dict:
    return dict(read(project).get(kind) or {})


def record(project: Project, kind: str, **values) -> dict:
    data = read(project)
    data[kind] = {**(data.get(kind) or {}), **values}
    _write(project, data)
    if data[kind].get(layout.names()["records"]["item_id"]):
        _inventory(project, kind, data[kind])
    return data[kind]


def mark_profiled(project: Project, kind: str, refresh_key: str | None) -> None:
    data = read(project)
    data.setdefault(kind, {})[layout.names()["records"]["profiled_refresh_id"]] = refresh_key
    _write(project, data)


def forget_kind(project: Project, kind: str) -> None:
    data = read(project)
    if (data.get(kind) or {}).pop(layout.names()["records"]["item_id"], None) is not None:
        _write(project, data)
    root = catalog_root(project)
    if root is not None:
        catalog_inventory.forget_kind(root, project.guid, kind)


def forget(project: Project, workspace_id: str, item_id: str) -> int:
    data = read(project)
    keys = layout.names()["records"]
    gone = [k for k, v in data.items() if isinstance(v, dict) and v.get(keys["workspace_id"]) == workspace_id and v.get(keys["item_id"]) == item_id]
    for kind in gone:
        data[kind].pop(keys["item_id"], None)
    if gone:
        _write(project, data)
    root = catalog_root(project)
    return len(gone) + (len(catalog_inventory.forget_deployment(root, workspace_id, item_id)) if root is not None else 0)


def catalog_root(project: Project) -> Path | None:
    return catalog_roots.catalog_root() if project.guid else None


def _inventory(project: Project, kind: str, entry: dict) -> None:
    root = catalog_root(project)
    if root is not None:
        catalog_inventory.record_deployment(root, project.guid, kind, str(entry.get(layout.names()["records"]["name"]) or ""), entry, project.requirement)


def _write(project: Project, data: dict) -> None:
    path = record_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    storage.atomic_text(path, json.dumps(data, indent=layout.names()["output"]["json_indent"], sort_keys=True) + "\n")
