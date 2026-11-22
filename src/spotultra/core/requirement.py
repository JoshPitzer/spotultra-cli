import uuid
from collections.abc import Mapping
from pathlib import Path

from .. import config
from ..errors import ProjectError
from . import datasource, extracted, raw, specyaml
from .catalog import layout as catalog_layout

RAW_DIR = raw.RAW_DIR
MANIFEST_FILE = raw.MANIFEST_FILE
EXTRACTED_DIR = extracted.EXTRACTED_DIR
PROJECTS_FILE = "projects.json"
FEEDBACK_DIR = "feedback"
OVERVIEW_KIND = "overview"
KINDS = (OVERVIEW_KIND, "objectives", "stakeholders", "questions", "definitions", "rules", "constraints", "sources", "acceptance")
DATA_SOURCE_KEY = "data_source"
FIELD_KEY = "field"
NAME_FIELD = "name"
SUMMARY_FIELD = "summary"
SINGLE_FIELDS = (NAME_FIELD, SUMMARY_FIELD)
NAME_MAX = 100
MESSAGES_PATH = ("messages", "core", "core.yaml")


def create(root: Path) -> dict:
    requirement_id = str(uuid.uuid4())
    home = root / catalog_layout.REQUIREMENTS_DIR / requirement_id
    raw.create(home)
    (home / FEEDBACK_DIR).mkdir()
    raw.write_json(home / PROJECTS_FILE, {catalog_layout.SEMANTIC_MODELS_DIR: [], catalog_layout.INTERACTIVE_REPORTS_DIR: []})
    extracted.create(home, KINDS)
    return {"requirement": requirement_id, "path": str(home), "created_utc": raw.now()}


def locate(root: Path, requirement_id: str) -> Path:
    home = root / catalog_layout.REQUIREMENTS_DIR / requirement_id
    if not raw.present(home):
        raise ProjectError(f"{home} is not a requirement in this catalog ({RAW_DIR}/{MANIFEST_FILE} missing); `spotultra requirement` lists them")
    return home


def find(root: Path, reference: str) -> Path:
    reference = (reference or "").strip()
    if not reference:
        raise ProjectError("name the requirement: its id or name; `spotultra requirement` lists them")
    candidates = homes(root)
    exact = [h for h in candidates if h.name == reference]
    prefix = [h for h in candidates if h.name.startswith(reference)]
    named = [h for h in candidates if (name(h) or "").casefold() == reference.casefold()]
    for found in (exact, prefix, named):
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise ProjectError(_texts()["several"].format(reference=reference, requirements=config.listed(h.name for h in found)))
    raise ProjectError(f"no requirement is {reference!r}; `spotultra requirement` lists them")


def named_sources(home: Path) -> list[str]:
    out = []
    for item in _items(home, "sources"):
        linked = item.get(DATA_SOURCE_KEY)
        if isinstance(linked, str) and linked not in out:
            out.append(linked)
    return out


def overview(home: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in _items(home, OVERVIEW_KIND):
        field, text = item.get(FIELD_KEY), item.get("text")
        if isinstance(field, str) and isinstance(text, str) and field not in found:
            found[field] = text
    return found


def name(home: Path) -> str | None:
    return overview(home).get(NAME_FIELD)


def summary(home: Path) -> str | None:
    return overview(home).get(SUMMARY_FIELD)


def _items(home: Path, kind: str) -> list[dict]:
    path = home / EXTRACTED_DIR / kind / f"{kind}.json"
    items = raw.read_json(path).get("items", []) if path.is_file() else []
    return [item for item in items if isinstance(item, dict)]


def projects_of(home: Path) -> dict[str, list[str]]:
    data = raw.read_json(home / PROJECTS_FILE) if (home / PROJECTS_FILE).is_file() else {}
    return {kind: list(data.get(kind) or []) for kind in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR)}


def register_project(home: Path, kind: str, project_id: str) -> None:
    data = projects_of(home)
    if project_id not in data[kind]:
        data[kind].append(project_id)
    raw.write_json(home / PROJECTS_FILE, data)


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.REQUIREMENTS_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and raw.present(p)) if folder.is_dir() else []


def listing(root: Path) -> list[dict]:
    return [
        {
            "requirement": home.name,
            "name": name(home),
            "about": summary(home),
            "documents": len(raw.manifest(home)["documents"]),
            "items": extracted.count(home, KINDS),
            "projects": sum(len(v) for v in raw.read_json(home / PROJECTS_FILE).values()),
        }
        for home in homes(root)
    ]


def check(home: Path, root: Path) -> dict:
    data_sources = {p.name for p in datasource.homes(root)}
    seen_fields: dict[str, str] = {}

    def extra(path: Path, item: Mapping, kind: str, errors: list[str]) -> bool:
        return _links(path, item, kind, errors, data_sources) and _overview(path, item, kind, errors, seen_fields)

    return extracted.write(home, extracted.check(home, KINDS, extra), "requirement")


def _links(path: Path, item: Mapping, kind: str, errors: list[str], data_sources: set[str]) -> bool:
    if DATA_SOURCE_KEY not in item:
        return True
    linked = item[DATA_SOURCE_KEY]
    if kind != "sources":
        errors.append(f"{specyaml.where(path, item, DATA_SOURCE_KEY)}: `{DATA_SOURCE_KEY}` belongs on sources items only")
        return False
    if not isinstance(linked, str) or linked not in data_sources:
        errors.append(f"{specyaml.where(path, item, DATA_SOURCE_KEY)}: data source {linked!r} is not in this catalog; `spotultra data-source` lists them")
        return False
    return True


def _overview(path: Path, item: Mapping, kind: str, errors: list[str], seen_fields: dict[str, str]) -> bool:
    if kind != OVERVIEW_KIND:
        if FIELD_KEY in item:
            errors.append(f"{specyaml.where(path, item, FIELD_KEY)}: `{FIELD_KEY}` belongs on {OVERVIEW_KIND} items only")
            return False
        return True
    where = specyaml.where(path, item, FIELD_KEY) if FIELD_KEY in item else specyaml.where(path, item, "id")
    field = item.get(FIELD_KEY)
    if not isinstance(field, str) or not field.strip():
        errors.append(f"{where}: {OVERVIEW_KIND} item needs `{FIELD_KEY}`, what the item states: {NAME_FIELD}, {SUMMARY_FIELD}, or another high-level fact")
        return False
    if field in SINGLE_FIELDS and field in seen_fields:
        errors.append(f"{where}: `{FIELD_KEY}: {field}` is already given in {seen_fields[field]}; a requirement has one {field}")
        return False
    seen_fields.setdefault(field, where)
    text = item.get("text")
    if field == NAME_FIELD and isinstance(text, str) and ("\n" in text.strip() or len(text.strip()) > NAME_MAX):
        errors.append(
            f"{specyaml.where(path, item, 'text')}: the {NAME_FIELD} is one line of at most {NAME_MAX} characters; "
            "it names the project and the items deployed from it"
        )
        return False
    return True


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["requirement"]
