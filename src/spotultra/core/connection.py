import shutil
from pathlib import Path

from .. import config, datafiles
from ..errors import ProjectError
from . import raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

RECORD_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["connection_record"]
PROFILE_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["project_paths"]["profile"]


def recorded_source(root: Path, connection_id: str, given: str | None, tenant_id: str) -> str | None:
    names, texts = config.data(*datafiles.EXCHANGE_LAYOUT), config.data(*datafiles.MESSAGES_CORE_CORE)["connection"]
    keys, path = names["connection_record"], home(root, connection_id) / RECORD_FILE
    if not path.is_file():
        return given
    held = raw.read_json(path)
    recorded, tenant = str(held.get(keys["data_source"]) or ""), str(held.get(keys["tenant_id"]) or "")
    folder = root / catalog_layout.DATA_SOURCES_DIR
    sources = {p.name for p in folder.iterdir() if (p / catalog_layout.DATA_SOURCE_FILE).is_file()} if folder.is_dir() else set()
    if recorded not in sources:
        plain = recorded == Path(recorded).name and recorded not in (".", "..")
        raise ProjectError(texts["recorded_gone" if plain else "recorded_invalid"].format(connection=connection_id, record=path, data_source=recorded))
    source = folder / recorded / catalog_layout.DATA_SOURCE_FILE
    if given and given != recorded:
        name = raw.read_json(source).get(names["data_source_record"]["name"])
        raise ProjectError(texts["recorded_elsewhere"].format(connection=connection_id, record=path, name=name, data_source=recorded))
    if tenant != tenant_id:
        raise ProjectError(texts["recorded_tenant"].format(connection=connection_id, record=path, recorded=tenant, tenant=tenant_id))
    return recorded


def store(root: Path, record: dict, given: str | None, tenant_id: str) -> dict:
    names, texts = config.data(*datafiles.EXCHANGE_LAYOUT), config.data(*datafiles.MESSAGES_CORE_CORE)["connection"]
    keys, entries = names["connection_record"], names["mapping_record"]
    connection_id = str(record.get(names["members"]["connection_id"]) or "").strip()
    if not connection_id:
        raise ProjectError(texts["no_id"])
    restoring = (home(root, connection_id) / RECORD_FILE).is_file()
    data_source_id = recorded_source(root, connection_id, given, tenant_id)
    mapping = catalog_mapping.mapping(root)
    if data_source_id not in mapping:
        if not restoring:
            raise ProjectError(texts["not_mapped"].format(data_source=data_source_id, mapping=catalog_layout.MAPPING_FILE))
        source = raw.read_json(root / catalog_layout.DATA_SOURCES_DIR / str(data_source_id) / catalog_layout.DATA_SOURCE_FILE)
        mapping[data_source_id] = {entries["name"]: source[names["data_source_record"]["name"]], entries["connections"]: {}}
    for other, entry in mapping.items():
        if other != data_source_id and _reaches(entry, connection_id):
            raise ProjectError(texts["reached"].format(connection=connection_id, name=entry.get(entries["name"]), other=other))
    folder = home(root, connection_id)
    folder.mkdir(parents=True, exist_ok=True)
    held = raw.read_json(folder / RECORD_FILE) if restoring else {}
    stored = {
        **held,
        keys["connection_id"]: connection_id,
        keys["data_source"]: data_source_id,
        keys["tenant_id"]: tenant_id,
        keys["observed_utc"]: config.now(),
        keys["connection"]: record,
    }
    raw.write_json(folder / RECORD_FILE, stored)
    connections = mapping[data_source_id].setdefault(entries["connections"], {}).setdefault(tenant_id, [])
    if connection_id not in connections:
        connections.append(connection_id)
    catalog_mapping.write_mapping(root, mapping)
    return stored


def _update(folder: Path, field: str, value: dict) -> None:
    path = folder / RECORD_FILE
    raw.write_json(path, {**raw.read_json(path), config.data(*datafiles.EXCHANGE_LAYOUT)["connection_record"][field]: value})


def record_probe(folder: Path, probe: dict) -> None:
    _update(folder, "probe", probe)


def record_profile(folder: Path, profile: dict) -> None:
    _update(folder, "profile", profile)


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


def credential(record: dict) -> str | None:
    members = config.data(*datafiles.EXCHANGE_LAYOUT)["members"]
    found = record.get(members["credential_details"]) or {}
    return found.get(members["credential_type"]) if isinstance(found, dict) else None


def stored_credential(stored: dict) -> str | None:
    return credential(stored.get(config.data(*datafiles.EXCHANGE_LAYOUT)["connection_record"]["connection"]) or {})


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
                shown["credential"]: credential(record),
                shown["data_source"]: (mapping.get(source) or {}).get(entries["name"]) or source,
                shown["observed_utc"]: stored.get(keys["observed_utc"]),
            }
        )
    return out


def _reaches(entry: dict, connection_id: str) -> bool:
    held = entry.get(config.data(*datafiles.EXCHANGE_LAYOUT)["mapping_record"]["connections"]) or {}
    return any(connection_id in ids for ids in held.values())


def mapped(root: Path, connection_id: str) -> list[str]:
    return [source for source, entry in catalog_mapping.mapping(root).items() if _reaches(entry, connection_id)]


def forget(root: Path, connection_id: str) -> list[str]:
    key = config.data(*datafiles.EXCHANGE_LAYOUT)["mapping_record"]
    found = catalog_mapping.mapping(root)
    reaching = [entry for entry in found.values() if _reaches(entry, connection_id)]
    for entry in reaching:
        kept = {tenant: [i for i in ids if i != connection_id] for tenant, ids in entry[key["connections"]].items()}
        entry[key["connections"]] = {tenant: ids for tenant, ids in kept.items() if ids}
    if reaching:
        catalog_mapping.write_mapping(root, found)
    folder = home(root, connection_id)
    if folder.is_dir():
        shutil.rmtree(folder)
    return [str(entry.get(key["name"]) or "") for entry in reaching]
