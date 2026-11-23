import uuid
from pathlib import Path

from .. import config
from ..errors import ProjectError
from . import extracted, raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

MESSAGES_PATH = ("messages", "core", "core.yaml")
RECORD_KEYS = ("exchange", "layout.yaml")
RECORD_FILE = catalog_layout.DATA_SOURCE_FILE
EXTRACTED_DIR = extracted.EXTRACTED_DIR
EXTRACTED_KINDS = tuple(config.data(*RECORD_KEYS)["extracted_kinds"]["data_source"].values())


def create(root: Path, name: str, kind: str, aliases: list[str] | None = None, about: str | None = None, no_connection: bool = False) -> dict:
    name = (name or "").strip()
    aliases = [a.strip() for a in aliases or [] if a.strip()]
    taken = _names(root)
    for candidate in (name, *aliases):
        if candidate.casefold() in taken:
            raise ProjectError(_texts()["taken"].format(candidate=candidate, id=taken[candidate.casefold()]))
    data_source_id = str(uuid.uuid4())
    home = root / catalog_layout.DATA_SOURCES_DIR / data_source_id
    raw.create(home)
    extracted.create(home, EXTRACTED_KINDS)
    names = config.data(*RECORD_KEYS)
    keys, entry = names["data_source_record"], names["mapping_record"]
    record = {
        keys["data_source"]: data_source_id,
        keys["name"]: name,
        keys["aliases"]: aliases,
        keys["kind"]: kind,
        keys["about"]: about or "",
        keys["created_utc"]: config.now(),
    }
    raw.write_json(home / RECORD_FILE, record)
    mapping = catalog_mapping.mapping(root)
    mapping[data_source_id] = {entry["name"]: name, entry["connections"]: {}}
    if no_connection:
        mapping[data_source_id][catalog_mapping.no_connection_key()] = True
    catalog_mapping.write_mapping(root, mapping)
    return {**record, names["result"]["path"]: str(home)}


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.DATA_SOURCES_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and (p / RECORD_FILE).is_file()) if folder.is_dir() else []


def record(home: Path) -> dict:
    return raw.read_json(home / RECORD_FILE)


def locate(root: Path, reference: str) -> Path:
    reference = (reference or "").strip()
    if not reference:
        raise ProjectError(_texts()["unnamed"])
    direct = root / catalog_layout.DATA_SOURCES_DIR / reference
    if (direct / RECORD_FILE).is_file():
        return direct
    found = _names(root).get(reference.casefold())
    if found:
        return root / catalog_layout.DATA_SOURCES_DIR / found
    texts, name = _texts(), _keys()["name"]
    known = config.listed(texts["known_item"].format(name=record(h)[name], id=h.name) for h in homes(root)) or texts["none"]
    raise ProjectError(texts["unknown"].format(reference=reference, known=known))


def listing(root: Path, tenant: str | None) -> list[dict]:
    mapping = catalog_mapping.mapping(root)
    names = config.data(*RECORD_KEYS)
    keys, shown, documents = names["data_source_record"], names["catalog_report"], names["raw_manifest"]["documents"]
    out = []
    for home in homes(root):
        rec = record(home)
        out.append(
            {
                shown["data_source"]: home.name,
                shown["name"]: rec.get(keys["name"]),
                shown["kind"]: rec.get(keys["kind"]),
                shown["aliases"]: ", ".join(rec.get(keys["aliases"]) or []),
                shown["documents"]: len(raw.manifest(home)[documents]),
                shown["items"]: extracted.count(home, EXTRACTED_KINDS),
                shown["connections"]: len(catalog_mapping.usable_connections(root, home.name, tenant, mapping)),
            }
        )
    return out


def check(home: Path) -> dict:
    return extracted.write(home, extracted.check(home, EXTRACTED_KINDS), config.data(*RECORD_KEYS)["catalog_report"]["data_source"])


def elsewhere(root: Path) -> dict[str, Path]:
    label, name = _texts()["label"], _keys()["name"]
    return {label.format(name=record(h)[name], id=h.name): h for h in homes(root)}


def _names(root: Path) -> dict[str, str]:
    keys = _keys()
    out = {}
    for home in homes(root):
        rec = record(home)
        for candidate in (rec.get(keys["name"]), *(rec.get(keys["aliases"]) or [])):
            if isinstance(candidate, str) and candidate.strip():
                out[candidate.strip().casefold()] = home.name
    return out


def _keys() -> dict:
    return config.data(*RECORD_KEYS)["data_source_record"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["datasource"]
