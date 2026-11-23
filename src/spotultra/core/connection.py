from pathlib import Path

from .. import config
from ..errors import ProjectError
from . import raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

LAYOUT_PATH = ("exchange", "layout.yaml")
MESSAGES_PATH = ("messages", "core", "core.yaml")
RECORD_FILE = config.data(*LAYOUT_PATH)["catalog_files"]["connection_record"]


def store(root: Path, record: dict, data_source_id: str, tenant_id: str) -> dict:
    names, texts = config.data(*LAYOUT_PATH), config.data(*MESSAGES_PATH)["connection"]
    keys, entries = names["connection_record"], names["mapping_record"]
    connection_id = str(record.get(names["members"]["connection_id"]) or "").strip()
    if not connection_id:
        raise ProjectError(texts["no_id"])
    mapping = catalog_mapping.mapping(root)
    if data_source_id not in mapping:
        raise ProjectError(texts["not_mapped"].format(data_source=data_source_id, mapping=catalog_layout.MAPPING_FILE))
    for other, entry in mapping.items():
        if other != data_source_id and any(connection_id in ids for ids in (entry.get(entries["connections"]) or {}).values()):
            raise ProjectError(texts["reached"].format(connection=connection_id, name=entry.get(entries["name"]), other=other))
    home = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / connection_id
    home.mkdir(parents=True, exist_ok=True)
    stored = {
        keys["connection_id"]: connection_id,
        keys["data_source"]: data_source_id,
        keys["tenant_id"]: tenant_id,
        keys["observed_utc"]: config.now(),
        keys["connection"]: record,
    }
    raw.write_json(home / RECORD_FILE, stored)
    connections = mapping[data_source_id].setdefault(entries["connections"], {}).setdefault(tenant_id, [])
    if connection_id not in connections:
        connections.append(connection_id)
    catalog_mapping.write_mapping(root, mapping)
    return stored


def home(root: Path, connection_id: str) -> Path:
    return root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / connection_id


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and (p / RECORD_FILE).is_file()) if folder.is_dir() else []


def listing(root: Path) -> list[dict]:
    mapping = catalog_mapping.mapping(root)
    names = config.data(*LAYOUT_PATH)
    keys, shown, members, entries = names["connection_record"], names["catalog_report"], names["members"], names["mapping_record"]
    out = []
    for home in homes(root):
        stored = raw.read_json(home / RECORD_FILE)
        record = stored.get(keys["connection"]) or {}
        details = record.get(members["connection_details"]) or {}
        source = stored.get(keys["data_source"])
        out.append(
            {
                shown["connection"]: home.name,
                shown["name"]: record.get(members["connection_name"]),
                shown["type"]: details.get(members["details_type"]),
                shown["path"]: details.get(members["details_path"]),
                shown["data_source"]: (mapping.get(source) or {}).get(entries["name"]) or source,
                shown["observed_utc"]: stored.get(keys["observed_utc"]),
            }
        )
    return out
