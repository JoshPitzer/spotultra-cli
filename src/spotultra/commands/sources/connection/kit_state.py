import json
from pathlib import Path

from ....core import storage
from ....core.catalog import layout as catalog_layout
from ....core.project import WORK_DIR
from ....exchange import layout
from ...shared.session.authorization import Authorized
from ...shared.session.project_records import record_keys


def path(root: Path) -> Path:
    return root / catalog_layout.PROFILING_DIR / WORK_DIR / layout.names()["records"]["file"]


def read(root: Path) -> dict:
    try:
        found = json.loads(path(root).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(root: Path, data: dict) -> None:
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    storage.atomic_json(target, data)


def item(root: Path, kind: str) -> dict:
    return dict(read(root).get(kind) or {})


def record(root: Path, kind: str, **values) -> None:
    data = read(root)
    data[kind] = {**(data.get(kind) or {}), **values}
    _write(root, data)


def forget(root: Path):
    def forgotten(kind: str) -> None:
        data = read(root)
        if (data.get(kind) or {}).pop(layout.names()["records"]["item_id"], None) is not None:
            _write(root, data)

    return forgotten


def workspace(root: Path, kinds: list[str]) -> str | None:
    data, records = read(root), layout.names()["records"]
    held = (str((data.get(kind) or {}).get(records["workspace_id"]) or "") for kind in kinds)
    return next((w for w in held if w), None) or data.get(record_keys()["authorized_workspace"])


def authorization(root: Path) -> Authorized:
    def write(values: dict) -> None:
        _write(root, {**read(root), **values})

    return Authorized(lambda: read(root), write)
