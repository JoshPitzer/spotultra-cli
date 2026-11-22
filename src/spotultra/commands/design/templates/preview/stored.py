import json
from pathlib import Path

from .....core import storage
from .....core.catalog import roots as catalog_roots
from .....errors import ProjectError
from .....exchange import layout

WORK_DIR = ".spotultra"
STATE_FILE = "state.json"
BUILD_DIR = "build"
ITEM_KEYS = (layout.names()["preview"]["kinds"]["model"], layout.names()["preview"]["kinds"]["report"])


def read(home: Path) -> dict:
    records = _state_document(home).get("tenants", {})
    if not isinstance(records, dict):
        raise ProjectError("preview state tenants must be a mapping")
    selected = records.get(catalog_roots.tenant(), {})
    if not isinstance(selected, dict):
        raise ProjectError("preview state for the selected tenant must be a mapping")
    return selected


def _state_document(home: Path) -> dict:
    path = home / WORK_DIR / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable preview state: {e}") from None
    return data if isinstance(data, dict) else {}


def write(home: Path, data: dict) -> None:
    path = home / WORK_DIR / STATE_FILE
    with storage.lock(path.with_suffix(".lock")):
        records = _state_document(home).get("tenants", {})
        if not isinstance(records, dict):
            raise ProjectError("preview state tenants must be a mapping")
        records = {**records, catalog_roots.tenant(): dict(data)}
        storage.atomic_json(path, {"tenants": records})
