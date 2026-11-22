import json
from pathlib import Path

from . import layout


def inventory(root: Path) -> dict:
    try:
        data = json.loads((root / layout.INVENTORY_FILE).read_text())
    except (OSError, ValueError):
        data = {}
    deployed = data.get("deployed") if isinstance(data, dict) else None
    return {"deployed": [e for e in deployed if isinstance(e, dict)] if isinstance(deployed, list) else []}


def _key(entry: dict) -> tuple:
    return entry.get(layout.INVENTORY_PROJECT), entry.get(layout.INVENTORY_KIND)


def record_deployment(root: Path, project: str, kind: str, name: str, values: dict, requirement: str | None = None) -> dict:
    data = inventory(root)
    entry = next((e for e in data[layout.exchange_names()["inventory"]["deployed"]] if _key(e) == (project, kind)), None)
    if entry is None:
        entry = {layout.INVENTORY_PROJECT: project, layout.INVENTORY_KIND: kind}
        data["deployed"].append(entry)
    entry[layout.INVENTORY_NAME] = name
    if requirement:
        entry["requirement"] = requirement
    entry.update({k: values[k] for k in layout.INVENTORY_KEYS if values.get(k) is not None})
    entry["recorded_utc"] = layout.now()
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


def forget_deployment(root: Path, workspace_id: str, item_id: str) -> list[dict]:
    data = inventory(root)
    gone = [e for e in data["deployed"] if e.get("workspace_id") == workspace_id and e.get("item_id") == item_id]
    if gone:
        data["deployed"] = [e for e in data["deployed"] if e not in gone]
        _write_inventory(root, data)
    return gone


def _write_inventory(root: Path, data: dict) -> None:
    (root / layout.INVENTORY_FILE).write_text(json.dumps(data, indent=1) + "\n")


def deployed_model(root: Path, project: str) -> tuple[str | None, str | None, str | None]:
    names = layout.exchange_names()
    records = names["records"]
    entry = next(
        (e for e in inventory(root)[names["inventory"]["deployed"]] if _key(e) == (project, layout.NAMING_KINDS[0]) and e.get(records["item_id"])), None
    )
    if entry is None:
        return None, None, None
    return entry.get(records["item_id"]), entry.get(records["workspace_id"]), entry.get(layout.INVENTORY_NAME)
