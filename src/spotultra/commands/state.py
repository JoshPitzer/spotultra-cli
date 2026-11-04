import json
from datetime import datetime, timezone
from pathlib import Path

from ..core import catalog
from ..core.project import WORK_DIR, Project
from ..errors import ProjectError, SpotUltraError

STATE_FILE = "state.json"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _path(project: Project):
    return project.path(WORK_DIR) / STATE_FILE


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


def item(project: Project, item_type: str, name: str) -> dict:
    return dict(read(project).get(f"{item_type}:{name}") or {})


def record(project: Project, item_type: str, name: str, **values) -> dict:
    data = read(project)
    key = f"{item_type}:{name}"
    data[key] = {**(data.get(key) or {}), **values}
    _write(project, data)
    if data[key].get("item_id"):
        _inventory(project, item_type, name, data[key])
    return data[key]


def forget(project: Project, workspace_id: str, item_id: str) -> int:
    data = read(project)
    gone = [k for k, v in data.items() if isinstance(v, dict) and v.get("workspace_id") == workspace_id and v.get("item_id") == item_id]
    if gone:
        _write(project, {k: v for k, v in data.items() if k not in gone})
    root = catalog_root(project)
    return len(gone) + (len(catalog.forget_deployment(root, workspace_id, item_id)) if root is not None else 0)


def catalog_root(project: Project) -> Path | None:
    try:
        root = catalog.resolve(None, project.dir) if project.requirement else catalog.find(project.dir)
    except SpotUltraError:
        return None
    if root is None or not (project.requirement or catalog.owns_project(root, project.dir)):
        return None
    return root


def _inventory(project: Project, item_type: str, name: str, entry: dict) -> None:
    root = catalog_root(project)
    if root is not None:
        catalog.record_deployment(root, project.dir, item_type, name, entry, project.requirement)


def _write(project: Project, data: dict) -> None:
    path = _path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
