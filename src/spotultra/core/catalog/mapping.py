import json
from pathlib import Path

from ... import config, datafiles
from ...errors import ProjectError
from . import layout


def mapping(root: Path) -> dict:
    path = root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["files"]["unreadable"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise ProjectError(layout.messages("mapping")["not_mapping"].format(path=path))
    return data


def write_mapping(root: Path, data: dict) -> None:
    (root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE).write_text(json.dumps(data, indent=layout.json_indent()) + "\n")


def usable_connections(root: Path, data_source_id: str, tenant: str | None, entries: dict | None = None) -> list[str]:
    held = ((mapping(root) if entries is None else entries).get(data_source_id) or {}).get(layout.exchange_names()["mapping_record"]["connections"]) or {}
    return list(held.get(tenant) or []) if tenant else []


def no_connection_key() -> str:
    return str(layout.exchange_names()["catalog_report"]["no_connection"])


def no_connection(root: Path, data_source_id: str, entries: dict | None = None) -> bool:
    return bool(((mapping(root) if entries is None else entries).get(data_source_id) or {}).get(no_connection_key()))
