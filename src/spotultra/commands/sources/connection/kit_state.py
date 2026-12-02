import json
from pathlib import Path

from .... import textfiles
from ....core import connection, storage
from ....core.catalog import layout as catalog_layout
from ....core.kit import names as kit_names
from ....core.project import WORK_DIR
from ....exchange import layout
from ...shared.session.authorization import Authorized
from ...shared.session.project_records import record_keys


def path(root: Path) -> Path:
    return root / catalog_layout.PROFILING_DIR / WORK_DIR / layout.names()["records"]["file"]


def connection_path(root: Path, connection_id: str) -> Path:
    return connection.home(root, connection_id) / WORK_DIR / layout.names()["records"]["file"]


def _held(target: Path) -> dict:
    try:
        found = json.loads(textfiles.read(target))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def read(root: Path) -> dict:
    return _held(path(root))


def _write(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    storage.atomic_json(target, data)


def item(target: Path, kind: str) -> dict:
    return dict(_held(target).get(kind) or {})


def record(target: Path, kind: str, **values) -> None:
    data = _held(target)
    data[kind] = {**(data.get(kind) or {}), **values}
    _write(target, data)


def forget(root: Path, connection_id: str):
    def forgotten(kind: str) -> None:
        target = connection_path(root, connection_id) if kind == kit_names.route()["kinds"]["pipeline"] else path(root)
        data = _held(target)
        if (data.get(kind) or {}).pop(layout.names()["records"]["item_id"], None) is not None:
            _write(target, data)

    return forgotten


def workspace(root: Path, kinds: list[str]) -> str | None:
    data, records = read(root), layout.names()["records"]
    held = (str((data.get(kind) or {}).get(records["workspace_id"]) or "") for kind in kinds)
    return next((w for w in held if w), None) or data.get(record_keys()["authorized_workspace"])


def authorization(root: Path) -> Authorized:
    def write(values: dict) -> None:
        _write(path(root), {**read(root), **values})

    return Authorized(lambda: read(root), write)
