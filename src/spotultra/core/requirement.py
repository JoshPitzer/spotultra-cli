import uuid
from collections.abc import Mapping
from pathlib import Path

from .. import config
from ..errors import ProjectError
from . import datasource, extracted, raw, specyaml
from .catalog import layout as catalog_layout

LAYOUT_PATH = ("exchange", "layout.yaml")
MESSAGES_PATH = ("messages", "core", "core.yaml")
RAW_DIR = raw.RAW_DIR
MANIFEST_FILE = raw.MANIFEST_FILE
EXTRACTED_DIR = extracted.EXTRACTED_DIR
PROJECTS_FILE = config.data(*LAYOUT_PATH)["catalog_files"]["requirement_projects"]
FEEDBACK_DIR = config.data(*LAYOUT_PATH)["catalog_files"]["feedback"]
OVERVIEW_KIND = config.data(*LAYOUT_PATH)["extracted_kinds"]["requirement"]["overview"]
KINDS = tuple(config.data(*LAYOUT_PATH)["extracted_kinds"]["requirement"].values())
FIELD_KEY = config.data(*LAYOUT_PATH)["extracted_item"]["field"]
NAME_FIELD = config.data(*LAYOUT_PATH)["overview_fields"]["name"]


def create(root: Path) -> dict:
    requirement_id = str(uuid.uuid4())
    home = root / catalog_layout.REQUIREMENTS_DIR / requirement_id
    raw.create(home)
    (home / FEEDBACK_DIR).mkdir()
    raw.write_json(home / PROJECTS_FILE, {catalog_layout.SEMANTIC_MODELS_DIR: [], catalog_layout.INTERACTIVE_REPORTS_DIR: []})
    extracted.create(home, KINDS)
    names = config.data(*LAYOUT_PATH)
    keys = names["requirement_listing"]
    return {keys["requirement"]: requirement_id, names["result"]["path"]: str(home), keys["created_utc"]: config.now()}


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
    key = _item_keys()["data_source"]
    out = []
    for item in _items(home, _kinds()["sources"]):
        linked = item.get(key)
        if isinstance(linked, str) and linked not in out:
            out.append(linked)
    return out


def overview(home: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    text_key = _item_keys()["text"]
    for item in _items(home, OVERVIEW_KIND):
        field, text = item.get(FIELD_KEY), item.get(text_key)
        if isinstance(field, str) and isinstance(text, str) and field not in found:
            found[field] = text
    return found


def name(home: Path) -> str | None:
    return overview(home).get(NAME_FIELD)


def summary(home: Path) -> str | None:
    return overview(home).get(_fields()["summary"])


def _items(home: Path, kind: str) -> list[dict]:
    names = config.data(*LAYOUT_PATH)
    path = home / EXTRACTED_DIR / kind / names["catalog_files"]["extracted_record"].format(kind=kind)
    items = raw.read_json(path).get(names["extracted_record"]["items"], []) if path.is_file() else []
    return [item for item in items if isinstance(item, dict)]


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
    names = config.data(*LAYOUT_PATH)
    keys, documents = names["requirement_listing"], names["raw_manifest"]["documents"]
    return [
        {
            keys["requirement"]: home.name,
            keys["name"]: name(home),
            keys["about"]: summary(home),
            keys["documents"]: len(raw.manifest(home)[documents]),
            keys["items"]: extracted.count(home, KINDS),
            keys["projects"]: sum(len(v) for v in raw.read_json(home / PROJECTS_FILE).values()),
        }
        for home in homes(root)
    ]


def check(home: Path, root: Path) -> dict:
    data_sources = {p.name for p in datasource.homes(root)}
    seen_fields: dict[str, str] = {}

    def extra(path: Path, item: Mapping, kind: str, errors: list[str]) -> bool:
        return _links(path, item, kind, errors, data_sources) and _overview(path, item, kind, errors, seen_fields)

    return extracted.write(home, extracted.check(home, KINDS, extra), config.data(*LAYOUT_PATH)["requirement_listing"]["requirement"])


def _links(path: Path, item: Mapping, kind: str, errors: list[str], data_sources: set[str]) -> bool:
    key = _item_keys()["data_source"]
    if key not in item:
        return True
    linked = item[key]
    if kind != _kinds()["sources"]:
        errors.append(_texts()["sources_only"].format(where=specyaml.where(path, item, key), key=key))
        return False
    if not isinstance(linked, str) or linked not in data_sources:
        errors.append(_texts()["not_in_catalog"].format(where=specyaml.where(path, item, key), linked=linked))
        return False
    return True


def _overview(path: Path, item: Mapping, kind: str, errors: list[str], seen_fields: dict[str, str]) -> bool:
    texts = _texts()
    if kind != OVERVIEW_KIND:
        if FIELD_KEY in item:
            errors.append(texts["overview_only"].format(where=specyaml.where(path, item, FIELD_KEY), key=FIELD_KEY, kind=OVERVIEW_KIND))
            return False
        return True
    keys, fields = _item_keys(), _fields()
    where = specyaml.where(path, item, FIELD_KEY) if FIELD_KEY in item else specyaml.where(path, item, keys["id"])
    field = item.get(FIELD_KEY)
    if not isinstance(field, str) or not field.strip():
        errors.append(texts["field"].format(where=where, kind=OVERVIEW_KIND, key=FIELD_KEY, name=NAME_FIELD, summary=fields["summary"]))
        return False
    if field in (NAME_FIELD, fields["summary"]) and field in seen_fields:
        errors.append(texts["repeated"].format(where=where, key=FIELD_KEY, field=field, first=seen_fields[field]))
        return False
    seen_fields.setdefault(field, where)
    text = item.get(keys["text"])
    limit = config.data(*catalog_layout.LIMITS_PATH)["requirement_name"]
    if field == NAME_FIELD and isinstance(text, str) and ("\n" in text.strip() or len(text.strip()) > limit):
        errors.append(texts["name_line"].format(where=specyaml.where(path, item, keys["text"]), name=NAME_FIELD, max=limit))
        return False
    return True


def _item_keys() -> dict:
    return config.data(*LAYOUT_PATH)["extracted_item"]


def _kinds() -> dict:
    return config.data(*LAYOUT_PATH)["extracted_kinds"]["requirement"]


def _fields() -> dict:
    return config.data(*LAYOUT_PATH)["overview_fields"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["requirement"]
