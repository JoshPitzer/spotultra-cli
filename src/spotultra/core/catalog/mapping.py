import json
from pathlib import Path

from ...errors import ProjectError
from . import layout


def mapping(root: Path) -> dict:
    path = root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable: {e}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected an object of data-source-id to connections")
    return data


def write_mapping(root: Path, data: dict) -> None:
    (root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE).write_text(json.dumps(data, indent=1) + "\n")


def usable_connections(root: Path, data_source_id: str, tenant: str | None, entries: dict | None = None) -> list[str]:
    held = ((mapping(root) if entries is None else entries).get(data_source_id) or {}).get("connections") or {}
    return list(held.get(tenant) or []) if tenant else []
