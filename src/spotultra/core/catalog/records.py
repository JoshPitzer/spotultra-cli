import json
import uuid
from pathlib import Path

from ... import config, textfiles
from ...errors import ProjectError
from .. import storage
from . import layout


def index_data(index: Path) -> dict:
    try:
        data = json.loads(storage.read_shared(index))
    except ValueError as e:
        raise ProjectError(layout.invalid_json(index, e)) from None
    return data if isinstance(data, dict) else {}


def default_id(index: Path) -> str | None:
    value = index_data(index).get(layout.exchange_names()["template_index"]["default"])
    return str(value) if value else None


def report_templates_dir(root: Path) -> Path:
    return root.parent / layout.TEMPLATES_DIR / layout.INTERACTIVE_REPORTS_DIR


def report_templates_index(root: Path) -> Path:
    index = report_templates_dir(root) / layout.REPORT_TEMPLATES_FILE
    if not index.is_file():
        raise ProjectError(layout.messages("records")["no_index"].format(index=index))
    return index


def report_template_dir(root: Path) -> Path:
    index = report_templates_index(root)
    template_id = default_id(index)
    if template_id is None:
        raise ProjectError(layout.messages("records")["no_default"].format(index=index))
    folder = storage.child_path(index.parent, template_id)
    if folder.is_symlink() or not folder.is_dir():
        raise ProjectError(layout.messages("records")["no_folder"].format(index=index, id=template_id, folder=index.parent))
    return folder


def template_path(path: Path) -> Path:
    if path.is_symlink():
        raise ProjectError(layout.messages("records")["symlink"].format(path=path))
    return path


def template_record(folder: Path) -> dict:
    path = template_path(template_path(folder) / layout.TEMPLATE_RECORD)
    try:
        data = json.loads(textfiles.read(path))
    except (OSError, ValueError) as e:
        raise ProjectError(layout.messages("records")["unreadable"].format(path=path, error=e)) from None
    keys = layout.exchange_names()["template_record"]
    if not isinstance(data, dict) or not isinstance(data.get(keys["name"]), str) or data.get(keys["report_template"]) != folder.name:
        raise ProjectError(layout.messages("records")["not_record"].format(path=path, id=folder.name))
    return data


def report_templates(root: Path) -> list[dict]:
    index = report_templates_index(root)
    default = default_id(index)
    homes = [p for p in index.parent.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / layout.TEMPLATE_RECORD).is_file()]
    names = layout.exchange_names()
    shown, keys = names["template_result"]["default"], names["template_record"]
    records = [{**template_record(home), shown: home.name == default} for home in homes]
    return sorted(records, key=lambda r: (not r[shown], str(r.get(keys["created_utc"])), r[keys["name"]]))


def is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def touch_report_template(folder: Path) -> dict:
    record = {**template_record(folder), layout.exchange_names()["template_record"]["modified_utc"]: config.now()}
    storage.atomic_json(folder / layout.TEMPLATE_RECORD, record)
    return record
