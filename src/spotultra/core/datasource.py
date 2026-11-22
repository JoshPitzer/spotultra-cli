import uuid
from pathlib import Path

from .. import config
from ..errors import ProjectError
from . import extracted, raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

RECORD_FILE = "data-source.json"
EXTRACTED_DIR = extracted.EXTRACTED_DIR
EXTRACTED_KINDS = ("entities", "attributes", "relationships", "codes", "temporal", "metrics", "controls", "operations")
MESSAGES_PATH = ("messages", "core", "core.yaml")
RECORD_KEYS = ("exchange", "layout.yaml")


def create(root: Path, name: str, kind: str, aliases: list[str] | None = None, about: str | None = None, no_connection: bool = False) -> dict:
    name = (name or "").strip()
    aliases = [a.strip() for a in aliases or [] if a.strip()]
    taken = _names(root)
    for candidate in (name, *aliases):
        if candidate.casefold() in taken:
            raise ProjectError(
                f"{candidate!r} already names data source {taken[candidate.casefold()]}; a data source is registered once, add aliases to it instead"
            )
    data_source_id = str(uuid.uuid4())
    home = root / catalog_layout.DATA_SOURCES_DIR / data_source_id
    raw.create(home)
    extracted.create(home, EXTRACTED_KINDS)
    record = {"data_source": data_source_id, "name": name, "aliases": aliases, "kind": kind, "about": about or "", "created_utc": raw.now()}
    raw.write_json(home / RECORD_FILE, record)
    mapping = catalog_mapping.mapping(root)
    mapping[data_source_id] = {"name": name, "connections": {}}
    if no_connection:
        mapping[data_source_id][catalog_mapping.no_connection_key()] = True
    catalog_mapping.write_mapping(root, mapping)
    return {**record, "path": str(home)}


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.DATA_SOURCES_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and (p / RECORD_FILE).is_file()) if folder.is_dir() else []


def record(home: Path) -> dict:
    return raw.read_json(home / RECORD_FILE)


def locate(root: Path, reference: str) -> Path:
    reference = (reference or "").strip()
    if not reference:
        raise ProjectError("name the data source: its id, name or alias; `spotultra data-source` lists them")
    direct = root / catalog_layout.DATA_SOURCES_DIR / reference
    if (direct / RECORD_FILE).is_file():
        return direct
    found = _names(root).get(reference.casefold())
    if found:
        return root / catalog_layout.DATA_SOURCES_DIR / found
    texts, name = _texts(), config.data(*RECORD_KEYS)["data_source_record"]["name"]
    known = config.listed(texts["known_item"].format(name=record(h)[name], id=h.name) for h in homes(root)) or texts["none"]
    raise ProjectError(texts["unknown"].format(reference=reference, known=known))


def listing(root: Path, tenant: str | None) -> list[dict]:
    mapping = catalog_mapping.mapping(root)
    out = []
    for home in homes(root):
        rec = record(home)
        out.append(
            {
                "data_source": home.name,
                "name": rec.get("name"),
                "kind": rec.get("kind"),
                "aliases": ", ".join(rec.get("aliases") or []),
                "documents": len(raw.manifest(home)["documents"]),
                "items": extracted.count(home, EXTRACTED_KINDS),
                catalog_layout.exchange_names()["catalog_report"]["connections"]: len(catalog_mapping.usable_connections(root, home.name, tenant, mapping)),
            }
        )
    return out


def check(home: Path) -> dict:
    return extracted.write(home, extracted.check(home, EXTRACTED_KINDS), "data_source")


def elsewhere(root: Path) -> dict[str, Path]:
    return {f"data source {record(h)['name']} ({h.name})": h for h in homes(root)}


def _names(root: Path) -> dict[str, str]:
    out = {}
    for home in homes(root):
        rec = record(home)
        for candidate in (rec.get("name"), *(rec.get("aliases") or [])):
            if isinstance(candidate, str) and candidate.strip():
                out[candidate.strip().casefold()] = home.name
    return out


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["datasource"]
