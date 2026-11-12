import json
from pathlib import Path

import yaml

from . import layout


def inventory(root: Path) -> dict:
    try:
        data = json.loads((root / layout.INVENTORY_FILE).read_text())
    except (OSError, ValueError):
        data = {}
    deployed = data.get("deployed") if isinstance(data, dict) else None
    return {"deployed": [e for e in deployed if isinstance(e, dict)] if isinstance(deployed, list) else []}


def owns_project(root: Path, project_dir: Path) -> bool:
    return (root / layout.PROJECTS_DIR).resolve() in project_dir.resolve().parents


def record_deployment(root: Path, project_dir: Path, item_type: str, name: str, values: dict, requirement: str | None = None) -> dict:
    data = inventory(root)
    project = str(project_dir.resolve().relative_to(root.resolve())) if owns_project(root, project_dir) else str(project_dir.resolve())
    entry = next((e for e in data["deployed"] if (e.get("project"), e.get("type"), e.get("name")) == (project, item_type, name)), None)
    if entry is None:
        entry = {"project": project, "type": item_type, "name": name}
        data["deployed"].append(entry)
    if requirement:
        entry["requirement"] = requirement
    entry.update({k: values[k] for k in layout.INVENTORY_KEYS if values.get(k) is not None})
    entry["recorded_utc"] = layout.now()
    _write_inventory(root, data)
    return entry


def forget_deployment(root: Path, workspace_id: str, item_id: str) -> list[dict]:
    data = inventory(root)
    gone = [e for e in data["deployed"] if e.get("workspace_id") == workspace_id and e.get("item_id") == item_id]
    if gone:
        data["deployed"] = [e for e in data["deployed"] if e not in gone]
        _write_inventory(root, data)
    return gone


def _write_inventory(root: Path, data: dict) -> None:
    (root / layout.INVENTORY_FILE).write_text(json.dumps(data, indent=1) + "\n")


def deployed_model(project_dir: Path) -> tuple[str | None, str | None]:
    settings = _yaml(project_dir / "spotultra.yaml")
    workspace = str(settings["workspace"]) if settings.get("workspace") else None
    try:
        state = json.loads((project_dir / ".spotultra" / "state.json").read_text())
    except (OSError, ValueError):
        state = {}
    deployed = [
        k.split(":", 1)[1]
        for k, v in state.items()
        if k.startswith("SemanticModel:") and isinstance(v, dict) and v.get("item_id") and not k.endswith(" Discovery")
    ]
    if deployed:
        return deployed[0], workspace
    declared = _yaml(project_dir / "model.yaml").get("name")
    return (str(declared) if declared else None), workspace


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}
