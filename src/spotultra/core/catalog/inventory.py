import json
from pathlib import Path

from ... import config, datafiles, textfiles
from ...errors import ProjectError
from .. import storage
from . import layout


def inventory(root: Path) -> dict:
    path, key = root / layout.INVENTORY_FILE, layout.exchange_names()["inventory"]["deployed"]
    if not path.exists():
        return {key: []}
    try:
        data = json.loads(textfiles.read(path))
    except (OSError, ValueError) as e:
        raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["files"]["unreadable"].format(path=path, error=e)) from None
    deployed = data.get(key) if isinstance(data, dict) else None
    if not isinstance(deployed, list):
        raise ProjectError(layout.messages("inventory")["not_inventory"].format(path=path, key=key))
    return {key: [e for e in deployed if isinstance(e, dict)]}


def _key(entry: dict) -> tuple:
    return entry.get(layout.INVENTORY_PROJECT), entry.get(layout.INVENTORY_KIND)


def record_deployment(root: Path, project: str, kind: str, name: str, values: dict, requirement: str | None = None) -> dict:
    data = inventory(root)
    keys = layout.exchange_names()["inventory"]
    entry = next((e for e in data[keys["deployed"]] if _key(e) == (project, kind)), None)
    if entry is None:
        entry = {layout.INVENTORY_PROJECT: project, layout.INVENTORY_KIND: kind}
        data[keys["deployed"]].append(entry)
    entry[layout.INVENTORY_NAME] = name
    if requirement:
        entry[keys["requirement"]] = requirement
    entry.update({k: values[k] for k in layout.INVENTORY_KEYS if values.get(k) is not None})
    entry[keys["recorded_utc"]] = config.now()
    _write_inventory(root, data)
    return entry


def forget_kind(root: Path, project: str, kind: str) -> list[dict]:
    data = inventory(root)
    deployed = layout.exchange_names()["inventory"]["deployed"]
    gone = [e for e in data[deployed] if _key(e) == (project, kind)]
    if gone:
        data[deployed] = [e for e in data[deployed] if e not in gone]
        _write_inventory(root, data)
    return gone


def entries_of(root: Path, project: str) -> list[dict]:
    return [e for e in inventory(root)[layout.exchange_names()["inventory"]["deployed"]] if e.get(layout.INVENTORY_PROJECT) == project]


def forget_deployment(root: Path, workspace_id: str, item_id: str) -> list[dict]:
    data = inventory(root)
    names = layout.exchange_names()
    deployed, records = names["inventory"]["deployed"], names["records"]
    gone = [e for e in data[deployed] if e.get(records["workspace_id"]) == workspace_id and e.get(records["item_id"]) == item_id]
    if gone:
        data[deployed] = [e for e in data[deployed] if e not in gone]
        _write_inventory(root, data)
    return gone


def _write_inventory(root: Path, data: dict) -> None:
    storage.atomic_json(root / layout.INVENTORY_FILE, data)


def deployed_model(root: Path, project: str) -> tuple[str | None, str | None, str | None]:
    names = layout.exchange_names()
    records = names["records"]
    entry = next((e for e in inventory(root)[names["inventory"]["deployed"]] if _key(e) == (project, layout.MODEL_KIND) and e.get(records["item_id"])), None)
    if entry is None:
        return None, None, None
    return entry.get(records["item_id"]), entry.get(records["workspace_id"]), entry.get(layout.INVENTORY_NAME)
