import json
from datetime import datetime, timezone
from pathlib import Path

from ...core.catalog import inventory as catalog_inventory
from ...core.catalog import roots as catalog_roots
from ...core.project import Project
from ...errors import ProjectError
from ...exchange import layout

STATE_FILE = "state.json"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _path(project: Project):
    return project.work / STATE_FILE


def read(project: Project) -> dict:
    path = _path(project)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text())
    except ValueError as e:
        raise ProjectError(f"{path} is not valid JSON ({e}); fix it or delete it to start over (deploys then need --replace)") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path} must hold a JSON object; fix it or delete it to start over (deploys then need --replace)")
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


def forget_kind(project: Project, kind: str) -> None:
    data = read(project)
    if (data.get(kind) or {}).pop(layout.names()["records"]["item_id"], None) is not None:
        _write(project, data)
    root = catalog_root(project)
    if root is not None:
        catalog_inventory.forget_kind(root, project.guid, kind)


def forget(project: Project, workspace_id: str, item_id: str) -> int:
    data = read(project)
    gone = [k for k, v in data.items() if isinstance(v, dict) and v.get("workspace_id") == workspace_id and v.get("item_id") == item_id]
    for kind in gone:
        data[kind].pop(layout.names()["records"]["item_id"], None)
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
    path = _path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
