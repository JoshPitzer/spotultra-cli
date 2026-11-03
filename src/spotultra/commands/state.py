import json
from datetime import datetime, timezone

from ..core.project import WORK_DIR, Project
from ..errors import ProjectError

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
    path = _path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return data[key]
