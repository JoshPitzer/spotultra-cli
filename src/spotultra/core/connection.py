from pathlib import Path

from ..errors import ProjectError
from . import raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

RECORD_FILE = "connection.json"


def store(root: Path, record: dict, data_source_id: str, tenant_id: str) -> dict:
    connection_id = str(record.get("id") or "").strip()
    if not connection_id:
        raise ProjectError("the connection record has no id")
    mapping = catalog_mapping.mapping(root)
    if data_source_id not in mapping:
        raise ProjectError(f"data source {data_source_id} is not in {catalog_layout.MAPPING_FILE}")
    for other, entry in mapping.items():
        if other != data_source_id and any(connection_id in ids for ids in (entry.get("connections") or {}).values()):
            raise ProjectError(f"connection {connection_id} already reaches data source {entry.get('name')} ({other}); a connection reaches one data source")
    home = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / connection_id
    home.mkdir(parents=True, exist_ok=True)
    stored = {"connection_id": connection_id, "data_source": data_source_id, "tenant_id": tenant_id, "observed_utc": raw.now(), "connection": record}
    raw.write_json(home / RECORD_FILE, stored)
    connections = mapping[data_source_id].setdefault("connections", {}).setdefault(tenant_id, [])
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
    out = []
    for home in homes(root):
        stored = raw.read_json(home / RECORD_FILE)
        record = stored.get("connection") or {}
        details = record.get("connectionDetails") or {}
        source = stored.get("data_source")
        out.append(
            {
                "connection": home.name,
                "name": record.get("displayName"),
                "type": details.get("type"),
                "path": details.get("path"),
                "data_source": (mapping.get(source) or {}).get("name") or source,
                "observed_utc": stored.get("observed_utc"),
            }
        )
    return out
