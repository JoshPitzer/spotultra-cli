import uuid
from pathlib import Path

from ..errors import ProjectError
from . import extracted, raw
from .catalog import layout as catalog_layout
from .catalog import mapping as catalog_mapping

RECORD_FILE = "data-source.json"
EXTRACTED_DIR = extracted.EXTRACTED_DIR
KINDS = ("relational", "files", "api", "static", "streaming")
EXTRACTED_KINDS = ("entities", "attributes", "relationships", "codes", "temporal", "metrics", "controls", "operations")


ASK = (
    "The user names the data source. Ask them what it is called and what kind it is (relational, files, api, static or streaming), "
    "then run `spotultra data-source new --name <their name> --kind <their kind>`. Never name a source from a requirement or a connection yourself, "
    "and never pick its kind: a source registered under a name the user did not give is a source nobody will find again."
)


def create(root: Path, name: str, kind: str, aliases: list[str] | None = None, about: str | None = None) -> dict:
    name = (name or "").strip()
    if not name and not kind:
        raise ProjectError(f"data-source new needs the user's answers. {ASK}")
    if not name:
        raise ProjectError(f"data-source new needs --name, what the user calls this data source. {ASK}")
    if kind not in KINDS:
        raise ProjectError(f"data-source new needs --kind, the kind the user says it is: one of {', '.join(KINDS)}. {ASK}")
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
    known = ", ".join(f"{record(h)['name']} ({h.name[:8]}…)" for h in homes(root)) or "none yet"
    raise ProjectError(
        f"no data source is called {reference!r}; known: {known}. A new one is a deliberate step: `spotultra data-source new --name <name> --kind <kind>`"
    )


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
