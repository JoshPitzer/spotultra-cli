import json
from pathlib import Path

from ..... import config
from .....core import storage
from .....core.catalog import roots as catalog_roots
from .....errors import ProjectError
from .....exchange import layout

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
COMMON_FILE = "common.yaml"
WORK_DIR = layout.names()["template_preview"]["work_folder"]
STATE_FILE = layout.names()["template_preview"]["state_file"]
BUILD_DIR = layout.names()["template_preview"]["build_folder"]
ITEM_KEYS = (layout.names()["preview"]["kinds"]["model"], layout.names()["preview"]["kinds"]["report"])


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["preview"]


def _keys() -> dict:
    return layout.names()["template_preview"]


def read(home: Path) -> dict:
    records = _state_document(home).get(_keys()["tenants"], {})
    if not isinstance(records, dict):
        raise ProjectError(_messages()["state_tenants"])
    selected = records.get(catalog_roots.tenant(), {})
    if not isinstance(selected, dict):
        raise ProjectError(_messages()["state_tenant"])
    return selected


def _state_document(home: Path) -> dict:
    path = home / WORK_DIR / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(_messages()["state_unreadable"].format(path=path, error=e)) from None
    return data if isinstance(data, dict) else {}


def write(home: Path, data: dict) -> None:
    keys = _keys()
    path = home / WORK_DIR / STATE_FILE
    with storage.lock(path.with_suffix(config.data(MESSAGES_DIR, COMMON_FILE)["files"]["lock_suffix"])):
        records = _state_document(home).get(keys["tenants"], {})
        if not isinstance(records, dict):
            raise ProjectError(_messages()["state_tenants"])
        records = {**records, catalog_roots.tenant(): dict(data)}
        storage.atomic_json(path, {keys["tenants"]: records})
