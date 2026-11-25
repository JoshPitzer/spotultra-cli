import uuid
from pathlib import Path

from .. import config, datafiles
from ..errors import ProjectError
from . import datasource, raw
from .catalog import layout as catalog_layout

RAW_DIR = raw.RAW_DIR
MANIFEST_FILE = raw.MANIFEST_FILE
RECORD_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["requirement_record"]
PROJECTS_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["requirement_projects"]
FEEDBACK_DIR = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["feedback"]


def create(root: Path, name: str | None, data_sources: list[str] | None = None) -> dict:
    name = _name(name)
    linked = _linked(root, data_sources or [])
    requirement_id = str(uuid.uuid4())
    home = root / catalog_layout.REQUIREMENTS_DIR / requirement_id
    raw.create(home)
    (home / FEEDBACK_DIR).mkdir()
    raw.write_json(home / PROJECTS_FILE, {catalog_layout.SEMANTIC_MODELS_DIR: [], catalog_layout.INTERACTIVE_REPORTS_DIR: []})
    keys = _keys()
    written = {keys["requirement"]: requirement_id, keys["name"]: name, keys["data_sources"]: linked, keys["created_utc"]: config.now()}
    raw.write_json(home / RECORD_FILE, written)
    return {**written, config.data(*datafiles.EXCHANGE_LAYOUT)["result"]["path"]: str(home)}


def update(root: Path, home: Path, name: str | None, data_sources: list[str] | None) -> dict:
    if not ((name or "").strip() or data_sources):
        raise ProjectError(_texts()["nothing_to_set"].format(requirement=home.name))
    keys = _keys()
    written = record(home)
    if (name or "").strip():
        written[keys["name"]] = _name(name)
    linked = [ds for ds in written.get(keys["data_sources"]) or [] if isinstance(ds, str)]
    written[keys["data_sources"]] = linked + [ds for ds in _linked(root, data_sources or []) if ds not in linked]
    raw.write_json(home / RECORD_FILE, written)
    return {**written, config.data(*datafiles.EXCHANGE_LAYOUT)["result"]["path"]: str(home)}


def authorize(home: Path, workspace: str) -> None:
    keys = _keys()
    written = record(home)
    held = [w for w in written.get(keys["authorized_workspaces"]) or [] if isinstance(w, str)]
    written[keys["authorized_workspaces"]] = held if workspace in held else [*held, workspace]
    written[keys["authorized_utc"]] = config.now()
    raw.write_json(home / RECORD_FILE, written)


def authorized(home: Path, workspace: str) -> bool:
    return workspace in (record(home).get(_keys()["authorized_workspaces"]) or [])


def workspace(home: Path) -> dict:
    held = record(home).get(_keys()["workspace"])
    return held if isinstance(held, dict) else {}


def set_workspace(home: Path, name: str | None, workspace_id: str) -> None:
    keys = _keys()
    written = record(home)
    written[keys["workspace"]] = {keys["workspace_name"]: name, keys["workspace_id"]: workspace_id}
    raw.write_json(home / RECORD_FILE, written)


def place(home: Path) -> tuple[bool, str | None] | None:
    keys, written = _keys(), record(home)
    if written.get(keys["in_catalog"]):
        return True, None
    return (False, str(written[keys["directory"]])) if written.get(keys["directory"]) else None


def set_place(home: Path, in_catalog: bool, directory: str | None) -> None:
    keys = _keys()
    written = {k: v for k, v in record(home).items() if k not in (keys["in_catalog"], keys["directory"])}
    written.update({keys["in_catalog"]: True} if in_catalog else {keys["directory"]: directory})
    raw.write_json(home / RECORD_FILE, written)


def record(home: Path) -> dict:
    return raw.read_json(home / RECORD_FILE) if (home / RECORD_FILE).is_file() else {}


def locate(root: Path, requirement_id: str) -> Path:
    home = root / catalog_layout.REQUIREMENTS_DIR / requirement_id
    if not raw.present(home):
        raise ProjectError(_texts()["not_requirement"].format(home=home, raw=RAW_DIR, manifest=MANIFEST_FILE))
    return home


def find(root: Path, reference: str) -> Path:
    reference = (reference or "").strip()
    if not reference:
        raise ProjectError(_texts()["unnamed"])
    candidates = homes(root)
    exact = [h for h in candidates if h.name == reference]
    prefix = [h for h in candidates if h.name.startswith(reference)]
    named = [h for h in candidates if (name(h) or "").casefold() == reference.casefold()]
    for found in (exact, prefix, named):
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise ProjectError(_texts()["several"].format(reference=reference, requirements=config.listed(h.name for h in found)))
    raise ProjectError(_texts()["unknown"].format(reference=reference))


def named_sources(home: Path) -> list[str]:
    return [ds for ds in record(home).get(_keys()["data_sources"]) or [] if isinstance(ds, str)]


def naming(root: Path, data_source_id: str) -> list[Path]:
    return [home for home in homes(root) if data_source_id in named_sources(home)]


def name(home: Path) -> str | None:
    value = record(home).get(_keys()["name"])
    return value.strip() if isinstance(value, str) and value.strip() else None


def projects_of(home: Path) -> dict[str, list[str]]:
    data = raw.read_json(home / PROJECTS_FILE) if (home / PROJECTS_FILE).is_file() else {}
    return {kind: list(data.get(kind) or []) for kind in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR)}


def register_project(home: Path, kind: str, project_id: str) -> None:
    data = projects_of(home)
    if project_id not in data[kind]:
        data[kind].append(project_id)
    raw.write_json(home / PROJECTS_FILE, data)


def unregister_project(home: Path, project_id: str) -> bool:
    data = projects_of(home)
    if not any(project_id in ids for ids in data.values()):
        return False
    raw.write_json(home / PROJECTS_FILE, {kind: [i for i in ids if i != project_id] for kind, ids in data.items()})
    return True


def homes(root: Path) -> list[Path]:
    folder = root / catalog_layout.REQUIREMENTS_DIR
    return sorted(p for p in folder.iterdir() if p.is_dir() and raw.present(p)) if folder.is_dir() else []


def listing(root: Path) -> list[dict]:
    names = config.data(*datafiles.EXCHANGE_LAYOUT)
    keys, documents = names["requirement_listing"], names["raw_manifest"]["documents"]
    return [
        {
            keys["requirement"]: home.name,
            keys["name"]: name(home),
            keys["documents"]: len(raw.manifest(home)[documents]),
            keys["projects"]: sum(len(v) for v in raw.read_json(home / PROJECTS_FILE).values()),
        }
        for home in homes(root)
    ]


def _name(given: str | None) -> str:
    given = (given or "").strip()
    if not given:
        raise ProjectError(_texts()["needs_name"])
    limit = config.data(*datafiles.CATALOG_LIMITS)["requirement_name"]
    if "\n" in given or len(given) > limit:
        raise ProjectError(_texts()["name_line"].format(max=limit))
    return given


def _linked(root: Path, references: list[str]) -> list[str]:
    out: list[str] = []
    for reference in references:
        found = datasource.locate(root, reference).name
        if found not in out:
            out.append(found)
    return out


def _keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["requirement_record"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["requirement"]
