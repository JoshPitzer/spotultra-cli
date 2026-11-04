import uuid
from collections.abc import Mapping
from pathlib import Path

from ..errors import ProjectError
from . import catalog, datasource, extracted, raw, specyaml

RAW_DIR = raw.RAW_DIR
MANIFEST_FILE = raw.MANIFEST_FILE
EXTRACTED_DIR = extracted.EXTRACTED_DIR
PROJECTS_FILE = "projects.json"
FEEDBACK_DIR = "feedback"
KINDS = ("objectives", "stakeholders", "questions", "definitions", "rules", "constraints", "sources", "acceptance")
DATA_SOURCE_KEY = "data_source"


def create(root: Path) -> dict:
    requirement_id = str(uuid.uuid4())
    home = root / catalog.REQUIREMENTS_DIR / requirement_id
    raw.create(home)
    (home / FEEDBACK_DIR).mkdir()
    raw.write_json(home / PROJECTS_FILE, {catalog.SEMANTIC_MODELS_DIR: [], catalog.INTERACTIVE_REPORTS_DIR: []})
    extracted.create(home, KINDS)
    return {"requirement": requirement_id, "path": str(home), "created_utc": raw.now()}


def locate(root: Path, requirement_id: str) -> Path:
    home = root / catalog.REQUIREMENTS_DIR / requirement_id
    if not raw.present(home):
        raise ProjectError(f"{home} is not a requirement in this catalog ({RAW_DIR}/{MANIFEST_FILE} missing); `spotultra requirement` lists them")
    return home


def find(root: Path, reference: str) -> Path:
    reference = (reference or "").strip()
    if not reference:
        raise ProjectError("name the requirement: its id or title; `spotultra requirement` lists them")
    candidates = homes(root)
    exact = [h for h in candidates if h.name == reference]
    prefix = [h for h in candidates if h.name.startswith(reference)]
    titled = [h for h in candidates if (_name(h) or "").casefold() == reference.casefold()]
    for found in (exact, prefix, titled):
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise ProjectError(f"{reference!r} matches several requirements: {', '.join(h.name for h in found)}")
    raise ProjectError(f"no requirement is {reference!r}; `spotultra requirement` lists them")


def named_sources(home: Path) -> list[str]:
    path = home / EXTRACTED_DIR / "sources" / "sources.json"
    items = raw.read_json(path).get("items", []) if path.is_file() else []
    out = []
    for item in items:
        linked = item.get(DATA_SOURCE_KEY) if isinstance(item, dict) else None
        if isinstance(linked, str) and linked not in out:
            out.append(linked)
    return out


def projects_of(home: Path) -> dict[str, list[str]]:
    data = raw.read_json(home / PROJECTS_FILE) if (home / PROJECTS_FILE).is_file() else {}
    return {kind: list(data.get(kind) or []) for kind in (catalog.SEMANTIC_MODELS_DIR, catalog.INTERACTIVE_REPORTS_DIR)}


def register_project(home: Path, kind: str, project_id: str) -> None:
    data = projects_of(home)
    if project_id not in data[kind]:
        data[kind].append(project_id)
    raw.write_json(home / PROJECTS_FILE, data)


def homes(root: Path) -> list[Path]:
    folder = root / catalog.REQUIREMENTS_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and raw.present(p)) if folder.is_dir() else []


def listing(root: Path) -> list[dict]:
    return [
        {
            "requirement": home.name,
            "name": _name(home),
            "about": _about(home),
            "documents": len(raw.manifest(home)["documents"]),
            "items": extracted.count(home, KINDS),
            "projects": sum(len(v) for v in raw.read_json(home / PROJECTS_FILE).values()),
        }
        for home in homes(root)
    ]


def _name(home: Path) -> str | None:
    documents = raw.manifest(home)["documents"]
    first = next((d for d in documents if d.get("kind") == "document" and d.get("name")), None) or next((d for d in documents if d.get("name")), None)
    if first is None:
        return None
    return _heading(home / first["file"]) or first["name"]


def _heading(path: Path) -> str | None:
    if path.suffix.lower() != ".md" or not path.is_file():
        return None
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("# "):
            return line[2:].strip() or None
    return None


def _about(home: Path) -> str | None:
    path = home / EXTRACTED_DIR / "objectives" / "objectives.json"
    items = raw.read_json(path).get("items", []) if path.is_file() else []
    return items[0].get("text") if items and isinstance(items[0], dict) else None


def check(home: Path, root: Path) -> dict:
    data_sources = {p.name for p in datasource.homes(root)}

    def links(path: Path, item: Mapping, kind: str, errors: list[str]) -> bool:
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

    return extracted.write(home, extracted.check(home, KINDS, links), "requirement")
