from pathlib import Path

from .. import config, datafiles
from ..errors import ProjectError
from . import raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

RECORD_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["connection_record"]
PROFILE_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["project_paths"]["profile"]


def store(root: Path, record: dict, data_source_id: str, tenant_id: str) -> dict:
    names, texts = config.data(*datafiles.EXCHANGE_LAYOUT), config.data(*datafiles.MESSAGES_CORE_CORE)["connection"]
    keys, entries = names["connection_record"], names["mapping_record"]
    connection_id = str(record.get(names["members"]["connection_id"]) or "").strip()
    if not connection_id:
        raise ProjectError(texts["no_id"])
    mapping = catalog_mapping.mapping(root)
    if data_source_id not in mapping:
        mapping[data_source_id] = _restored(root, connection_id, data_source_id)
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


def _restored(root: Path, connection_id: str, data_source_id: str) -> dict:
    names, texts = config.data(*datafiles.EXCHANGE_LAYOUT), config.data(*datafiles.MESSAGES_CORE_CORE)["connection"]
    held, source = home(root, connection_id) / RECORD_FILE, root / catalog_layout.DATA_SOURCES_DIR / data_source_id / catalog_layout.DATA_SOURCE_FILE
    if not (held.is_file() and source.is_file() and raw.read_json(held).get(names["connection_record"]["data_source"]) == data_source_id):
        raise ProjectError(texts["not_mapped"].format(data_source=data_source_id, mapping=catalog_layout.MAPPING_FILE))
    entries = names["mapping_record"]
    return {entries["name"]: raw.read_json(source)[names["data_source_record"]["name"]], entries["connections"]: {}}


def home(root: Path, connection_id: str) -> Path:
    return root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / connection_id


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and (p / RECORD_FILE).is_file()) if folder.is_dir() else []


def profiled(root: Path, connection_id: str) -> bool:
    return (home(root, connection_id) / PROFILE_FILE).is_file()


def profile(root: Path, connection_id: str) -> dict:
    record = home(root, connection_id) / RECORD_FILE
    if not profiled(root, connection_id) or not record.is_file():
        return {}
    return raw.read_json(record).get(config.data(*datafiles.EXCHANGE_LAYOUT)["connection_record"]["profile"]) or {}


def details(stored: dict) -> tuple[str | None, str | None]:
    names = config.data(*datafiles.EXCHANGE_LAYOUT)
    members = names["members"]
    found = (stored.get(names["connection_record"]["connection"]) or {}).get(members["connection_details"]) or {}
    return found.get(members["details_type"]), found.get(members["details_path"])


def stored_details(root: Path, connection_id: str) -> tuple[str | None, str | None]:
    record = home(root, connection_id) / RECORD_FILE
    return details(raw.read_json(record)) if record.is_file() else (None, None)


def listing(root: Path) -> list[dict]:
    mapping = catalog_mapping.mapping(root)
    names = config.data(*datafiles.EXCHANGE_LAYOUT)
    keys, shown, members, entries = names["connection_record"], names["catalog_report"], names["members"], names["mapping_record"]
    out = []
    for home in homes(root):
        stored = raw.read_json(home / RECORD_FILE)
        record = stored.get(keys["connection"]) or {}
        kind, path = details(stored)
        source = stored.get(keys["data_source"])
        out.append(
            {
                shown["connection"]: home.name,
                shown["name"]: record.get(members["connection_name"]),
                shown["type"]: kind,
                shown["path"]: path,
                shown["data_source"]: (mapping.get(source) or {}).get(entries["name"]) or source,
                shown["observed_utc"]: stored.get(keys["observed_utc"]),
            }
        )
    return out
