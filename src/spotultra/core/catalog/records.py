import json
import uuid
from pathlib import Path

from ...errors import ProjectError
from .. import storage
from . import layout


def index_data(index: Path) -> dict:
    try:
        data = json.loads(index.read_text())
    except ValueError as e:
        raise ProjectError(f"{index}: invalid JSON: {e}") from None
    return data if isinstance(data, dict) else {}


def default_id(index: Path) -> str | None:
    value = index_data(index).get("default")
    return str(value) if value else None


def report_templates_index(root: Path) -> Path:
    index = root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR / layout.REPORT_TEMPLATES_FILE
    if not index.is_file():
        raise ProjectError(f"{index} is missing: the catalog names no default report template; `spotultra catalog init` writes it")
    return index


def report_template_dir(root: Path) -> Path:
    index = report_templates_index(root)
    template_id = default_id(index)
    if template_id is None:
        raise ProjectError(f"{index}: `default` names no report template")
    folder = storage.child_path(index.parent, template_id)
    if folder.is_symlink() or not folder.is_dir():
        raise ProjectError(f"{index}: the default report template {template_id} has no folder under {index.parent}")
    return folder


def template_path(path: Path) -> Path:
    if path.is_symlink():
        raise ProjectError(f"{path}: report template files and assets cannot be symbolic links")
    return path


def template_record(folder: Path) -> dict:
    path = template_path(template_path(folder) / layout.TEMPLATE_RECORD)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable report template record: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or data.get("report_template") != folder.name:
        raise ProjectError(f"{path}: expected a record with `report_template` {folder.name} and a `name`")
    return data


def report_templates(root: Path) -> list[dict]:
    index = report_templates_index(root)
    default = default_id(index)
    homes = [p for p in index.parent.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / layout.TEMPLATE_RECORD).is_file()]
    records = [{**template_record(home), "default": home.name == default} for home in homes]
    return sorted(records, key=lambda r: (not r["default"], str(r.get("created_utc")), r["name"]))


def is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def touch_report_template(folder: Path) -> dict:
    record = {**template_record(folder), "modified_utc": layout.now()}
    (folder / layout.TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    return record
