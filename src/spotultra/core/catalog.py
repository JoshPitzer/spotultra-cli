import hashlib
import json
import os
import platform
import shutil
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import yaml

from .. import config
from ..errors import ProjectError
from . import storage

CATALOG_DIR = "spotultra-catalog"
SCAFFOLD_FILE = "scaffold.json"
LOGOS_DIR = "_logos"
DEFAULT_LOGO_FILE = "default-logo.json"
HOST_SYSTEMS = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}
SCAFFOLD_VERSION = 1
README_FILE = "README.md"
TEMPLATE_FILE = "catalog.md"
VISUAL_AUTHORING_FILE = "visual-authoring/index.yaml"
INVENTORY_FILE = "inventory.json"
DATA_SOURCES_DIR = "data-sources"
CONNECTIONS_DIR = "connections"
MAPPING_FILE = "mapping.json"
REQUIREMENTS_DIR = "requirements"
PROJECTS_DIR = "projects"
SEMANTIC_MODELS_DIR = "semantic-models"
INTERACTIVE_REPORTS_DIR = "interactive-reports"
DIRS = (
    f"{DATA_SOURCES_DIR}/{CONNECTIONS_DIR}",
    REQUIREMENTS_DIR,
    f"{PROJECTS_DIR}/{SEMANTIC_MODELS_DIR}",
    f"{PROJECTS_DIR}/{INTERACTIVE_REPORTS_DIR}",
)
INVENTORY_KEYS = ("workspace_id", "item_id", "deployed_at", "refreshed_at", "model_id")
SETTINGS_DIR = "_settings"
SETTINGS_SOURCE_DIR = "settings"
SETTINGS_README = "README.md"
NAMING_FILE = "naming-conventions.yaml"
REPORT_TEMPLATES_DIR = "report-templates"
REPORT_TEMPLATES_FILE = "report-templates.json"
PALETTE_BASELINE_FILE = "palette-baseline.yaml"
TEMPLATE_RECORD = "report-template.json"
DEFAULT_TEMPLATE = "spotultra-default"
TEMPLATE_FILES = ("theme", "layout", "visuals", "rules", "power-bi-theme", "styles")
VISUALS_KIND = "visuals"
VISUAL_CATALOG_FILE = "visual-catalog.yaml"
ASSETS_DIR = "assets"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg")
EXAMPLES_DIR = "_processing/_images"
EXAMPLES_RAW_DIR = "_raw"
EXAMPLES_STAGE_DIR = "_stage"
EXAMPLES_MANIFEST = "manifest.json"
EXAMPLES_LOCKS_DIR = "_locks"
EXAMPLE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
PREVIEW_DIR = "preview"
NAMING_KINDS = ("semantic_model", "report", "discovery", "probe")
POINTER_FILE = "catalog.json"
KNOWN_KEY = "known"
CATALOG_ENV = "SPOTULTRA_CATALOG"
ASK = (
    "ask the user where the SpotUltra catalog should go and run `spotultra catalog init --chosen-by-user <location>`, "
    "or set SPOTULTRA_CATALOG to an existing one"
)


def create(location: str | Path, tenant_id: str | None, force: bool = False) -> dict:
    parent = Path(location).expanduser().resolve()
    if not parent.is_dir():
        raise ProjectError(f"{parent} is not an existing directory; the catalog is created inside the location the user chose")
    root = parent / CATALOG_DIR
    marker = root / SCAFFOLD_FILE
    if marker.exists() and not force:
        raise ProjectError(f"{root} is already a SpotUltra catalog (scaffold version {read(root)['scaffold_version']}); pass --force to rewrite its scaffold")
    if root.exists() and any(root.iterdir()) and not marker.exists() and not force:
        raise ProjectError(f"{root} exists and is not empty; choose another location or pass --force")
    root.mkdir(exist_ok=True)
    for name in DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    scaffold = {
        "scaffold_version": SCAFFOLD_VERSION,
        "created_utc": _now(),
        "tenant_id": tenant_id,
        "os": host_os(),
    }
    marker.write_text(json.dumps(scaffold, indent=1) + "\n")
    for path, empty in ((root / INVENTORY_FILE, {"deployed": []}), (root / DATA_SOURCES_DIR / MAPPING_FILE, {})):
        if not path.exists() or force:
            path.write_text(json.dumps(empty, indent=1) + "\n")
    (root / README_FILE).write_text(readme())
    write_settings(root, force)
    remember(root)
    return {"catalog": str(root), **scaffold}


def write_settings(root: Path, force: bool = False) -> Path:
    source, settings = settings_source(), root / SETTINGS_DIR
    templates = source / REPORT_TEMPLATES_DIR
    for shipped in sorted(p for p in source.rglob("*") if p.is_file() and templates not in p.parents):
        target = settings / shipped.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
    write_report_templates(root, force)
    return settings


def write_report_templates(root: Path, force: bool = False) -> Path:
    templates = root / SETTINGS_DIR / REPORT_TEMPLATES_DIR
    index = templates / REPORT_TEMPLATES_FILE
    write_palette_baseline(root, force)
    write_logos(root, force)
    if index.is_file() and not force:
        return templates
    template_id = _shipped_id(templates) or str(uuid.uuid4())
    folder = templates / template_id
    folder.mkdir(parents=True, exist_ok=True)
    shipped = settings_source() / REPORT_TEMPLATES_DIR / DEFAULT_TEMPLATE
    for kind in TEMPLATE_FILES:
        if kind == VISUALS_KIND:
            (folder / f"{kind}.yaml").write_text(yaml.safe_dump(catalog_vocabulary(), sort_keys=False, default_flow_style=None, width=float("inf")))
        else:
            (folder / f"{kind}.yaml").write_text((shipped / f"{kind}.yaml").read_text())
    (folder / ASSETS_DIR).mkdir(exist_ok=True)
    now = _now()
    created = now
    if (folder / TEMPLATE_RECORD).is_file():
        try:
            created = str(json.loads((folder / TEMPLATE_RECORD).read_text()).get("created_utc") or now)
        except ValueError:
            created = now
    record = {"report_template": template_id, "name": DEFAULT_TEMPLATE, "created_utc": created, "modified_utc": now}
    (folder / TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    current = _default_id(index) if index.is_file() else None
    if not (current and (templates / current / TEMPLATE_RECORD).is_file()):
        index.write_text(json.dumps({"default": template_id}, indent=1) + "\n")
    return templates


def write_palette_baseline(root: Path, force: bool = False) -> None:
    path = root / SETTINGS_DIR / REPORT_TEMPLATES_DIR / PALETTE_BASELINE_FILE
    if path.is_file() and not force:
        return
    theme = yaml.safe_load((settings_source() / REPORT_TEMPLATES_DIR / DEFAULT_TEMPLATE / "theme.yaml").read_text())
    baseline = {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    storage.atomic_text(path, yaml.safe_dump(baseline, sort_keys=False))


def _shipped_id(templates: Path) -> str | None:
    if not templates.is_dir():
        return None
    for home in sorted(p for p in templates.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / TEMPLATE_RECORD).is_file()):
        try:
            if json.loads((home / TEMPLATE_RECORD).read_text()).get("name") == DEFAULT_TEMPLATE:
                return home.name
        except ValueError:
            continue
    return None


def _template_index_data(index: Path) -> dict:
    try:
        data = json.loads(index.read_text())
    except ValueError as e:
        raise ProjectError(f"{index}: invalid JSON: {e}") from None
    return data if isinstance(data, dict) else {}


def _default_id(index: Path) -> str | None:
    value = _template_index_data(index).get("default")
    return str(value) if value else None


def report_templates_index(root: Path) -> Path:
    index = root / SETTINGS_DIR / REPORT_TEMPLATES_DIR / REPORT_TEMPLATES_FILE
    if not index.is_file():
        raise ProjectError(f"{index} is missing: the catalog names no default report template; `spotultra catalog init` writes it")
    return index


def report_template_dir(root: Path) -> Path:
    index = report_templates_index(root)
    template_id = _default_id(index)
    if template_id is None:
        raise ProjectError(f"{index}: `default` names no report template")
    folder = storage.child_path(index.parent, template_id)
    if folder.is_symlink() or not folder.is_dir():
        raise ProjectError(f"{index}: the default report template {template_id} has no folder under {index.parent}")
    return folder


def template_record(folder: Path) -> dict:
    path = _template_path(_template_path(folder) / TEMPLATE_RECORD)
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable report template record: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or data.get("report_template") != folder.name:
        raise ProjectError(f"{path}: expected a record with `report_template` {folder.name} and a `name`")
    return data


def report_templates(root: Path) -> list[dict]:
    index = report_templates_index(root)
    default = _default_id(index)
    homes = [p for p in index.parent.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / TEMPLATE_RECORD).is_file()]
    records = [{**template_record(home), "default": home.name == default} for home in homes]
    return sorted(records, key=lambda r: (not r["default"], str(r.get("created_utc")), r["name"]))


def locate_report_template(root: Path, reference: str | None) -> Path:
    reference = (reference or "").strip()
    if not reference:
        return report_template_dir(root)
    templates = report_templates(root)
    by_id = [t for t in templates if t["report_template"] == reference]
    by_name = [t for t in templates if t["name"].casefold() == reference.casefold()]
    found = by_id or by_name
    if found:
        return report_templates_index(root).parent / found[0]["report_template"]
    by_prefix = [t for t in templates if t["report_template"].startswith(reference)]
    if len(by_prefix) == 1:
        return report_templates_index(root).parent / by_prefix[0]["report_template"]
    if by_prefix:
        several = ", ".join(f"{t['name']} ({t['report_template']})" for t in by_prefix)
        raise ProjectError(f"{reference!r} begins several report template ids: {several}. Give more of the id, or the name")
    known = ", ".join(f"{t['name']} ({t['report_template'][:8]}…)" for t in templates) or "none"
    raise ProjectError(f"no report template is called {reference!r}; known: {known}. `spotultra report-template` lists them")


@contextmanager
def template_lock(root: Path):
    index = report_templates_index(root)
    with storage.lock(index.with_suffix(".lock")):
        for target in storage.pending_directories(index.parent):
            if _is_uuid(target.name):
                storage.recover_directory(target)
        data = _template_index_data(index)
        if "pending_default" in data:
            pending = data.pop("pending_default")
            if not isinstance(pending, str) or not _is_uuid(pending):
                raise ProjectError(f"{index}: invalid pending default template id")
            target = index.parent / pending
            if target.is_dir():
                data["default"] = template_record(target)["report_template"]
            storage.atomic_json(index, data)
        yield


def publish_report_template(source: Path, folder: Path, record: dict, prepare: Callable[[Path], dict] | None = None) -> dict:
    with storage.staged_directory(folder) as staged:
        if source == folder:
            shutil.copytree(source, staged, dirs_exist_ok=True, symlinks=True)
        else:
            for kind in TEMPLATE_FILES:
                path = _template_path(source / f"{kind}.yaml")
                shutil.copy2(path, staged / path.name)
            (staged / ASSETS_DIR).mkdir()
            for name, data in read_assets(source).items():
                (staged / ASSETS_DIR / name).write_bytes(data)
        changes = prepare(staged) if prepare else {}
        if "example_source" in changes:
            record = {**record, "example_source": changes["example_source"]}
        elif source != folder and (origin := template_record(source).get("example_source")):
            record = {**record, "example_source": origin}
        (staged / TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    return {**record, **changes}


def new_report_template(root: Path, name: str | None, source: Path | None = None, default: bool = False, prepare: Callable[[Path], dict] | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ProjectError("name the template: `--name <what the user calls this house style>`")
    if _is_uuid(name):
        raise ProjectError(f"{name!r} is an id, not a name: a template's name is what the user calls it")
    index = report_templates_index(root)
    taken = [t for t in report_templates(root) if t["name"].casefold() == name.casefold()]
    if taken:
        raise ProjectError(f"a report template is already called {name!r} ({taken[0]['report_template']}); `spotultra report-template set` changes it")
    source = source or report_template_dir(root)
    template_id = str(uuid.uuid4())
    folder = index.parent / template_id
    now = _now()
    record = {"report_template": template_id, "name": name, "created_utc": now, "modified_utc": now}
    if default:
        previous = _template_index_data(index)
        storage.atomic_json(index, {**previous, "pending_default": template_id})
    try:
        made = publish_report_template(source, folder, record, prepare)
        if default:
            set_default_report_template(root, folder)
    except BaseException:
        if default:
            if folder.is_dir():
                shutil.rmtree(folder)
            storage.atomic_json(index, previous)
        raise
    return {**made, "default": default, "from": source.name}


def update_report_template(folder: Path, prepare: Callable[[Path], dict]) -> dict:
    record = {**template_record(folder), "modified_utc": _now()}
    return publish_report_template(folder, folder, record, prepare)


def _is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def set_default_report_template(root: Path, folder: Path) -> dict:
    index = report_templates_index(root)
    storage.atomic_json(index, {"default": folder.name})
    return {"default": folder.name}


def touch_report_template(folder: Path) -> dict:
    record = {**template_record(folder), "modified_utc": _now()}
    (folder / TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    return record


def settings_source() -> Path:
    path = config.data_root() / SETTINGS_SOURCE_DIR
    if not path.is_dir():
        raise ProjectError(f"shipped settings missing: {path}")
    return path


def report_template(root: Path) -> dict:
    return read_report_template(report_template_dir(root))


def catalog_vocabulary() -> dict:
    path = settings_source() / PREVIEW_DIR / VISUAL_CATALOG_FILE
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(f"{path}: cannot read the shipped visual catalog: {e}") from None
    vocabulary = data.get("vocabulary") if isinstance(data, dict) else None
    if not isinstance(vocabulary, dict) or not vocabulary:
        raise ProjectError(f"{path}: the visual catalog declares no vocabulary for the default report template")
    return vocabulary


def shipped_report_template() -> dict:
    return read_report_template(settings_source() / REPORT_TEMPLATES_DIR / DEFAULT_TEMPLATE, visuals=catalog_vocabulary())


def logos_dir(root: Path) -> Path:
    return root / SETTINGS_DIR / REPORT_TEMPLATES_DIR / LOGOS_DIR


def write_logos(root: Path, force: bool = False) -> Path:
    source, home = settings_source() / REPORT_TEMPLATES_DIR / LOGOS_DIR, logos_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    for shipped in sorted(p for p in source.iterdir() if p.is_file() and not p.name.startswith(".")):
        target = home / shipped.name
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
    return home


def _default_logo_name(root: Path) -> str | None:
    index = logos_dir(root) / DEFAULT_LOGO_FILE
    if not index.is_file():
        return None
    try:
        data = json.loads(index.read_text())
    except ValueError as e:
        raise ProjectError(f"{index}: invalid JSON: {e}") from None
    value = data.get("default") if isinstance(data, dict) else None
    return str(value) if value else None


def logos(root: Path) -> list[dict]:
    home, default = logos_dir(root), _default_logo_name(root)
    files = sorted(p for p in home.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_SUFFIXES) if home.is_dir() else []
    return [{"logo": p.stem, "file": p.name, "default": p.stem == default} for p in files]


def default_logo(root: Path) -> Path:
    index = logos_dir(root) / DEFAULT_LOGO_FILE
    name = _default_logo_name(root)
    if name is None:
        raise ProjectError(
            f"{index} names no default logo; `catalog init` writes it and `spotultra report-template logo <name> --default` names one of the catalog's logos"
        )
    found = [entry for entry in logos(root) if entry["logo"] == name]
    if not found:
        raise ProjectError(f"{index}: the default logo {name!r} is not in {index.parent}; `spotultra report-template logo` lists the catalog's logos")
    return index.parent / found[0]["file"]


def add_logo(root: Path, source: str | Path, name: str | None = None, replace: bool = False) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(f"{path} not found")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ProjectError(f"{path.name}: a logo is an image ({', '.join(IMAGE_SUFFIXES)})")
    name = (name or path.stem).strip()
    home = logos_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    target = storage.child_path(home, name, path.suffix.lower())
    held = [home / entry["file"] for entry in logos(root) if entry["logo"] == name]
    if held and not replace:
        raise ProjectError(f"the catalog already holds a logo called {name}; pass --replace to overwrite it")
    data = path.read_bytes()
    for old in held:
        old.unlink()
    target.write_bytes(data)
    if _default_logo_name(root) is None:
        storage.atomic_json(home / DEFAULT_LOGO_FILE, {"default": name})
    return {"logo": name, "file": target.name, "logos": logos(root)}


def logo(root: Path, name: str | None = None) -> Path:
    if not (name or "").strip():
        return default_logo(root)
    found = [entry for entry in logos(root) if entry["logo"] == name.strip()]
    if not found:
        known = ", ".join(entry["logo"] for entry in logos(root)) or "none"
        raise ProjectError(f"no logo is called {name!r}; known: {known}. `spotultra report-template logo --file <image>` adds one")
    return logos_dir(root) / found[0]["file"]


def set_default_logo(root: Path, name: str) -> dict:
    chosen = logo(root, name)
    storage.atomic_json(logos_dir(root) / DEFAULT_LOGO_FILE, {"default": chosen.stem})
    return {"default": chosen.stem}


def preview_dir(root: Path) -> Path:
    return root / SETTINGS_DIR / PREVIEW_DIR


def _template_path(path: Path) -> Path:
    if path.is_symlink():
        raise ProjectError(f"{path}: report template files and assets cannot be symbolic links")
    return path


def read_report_template(base: Path, authoring: bool = True, visuals: dict | None = None) -> dict:
    _template_path(base)
    found = {}
    for kind in TEMPLATE_FILES:
        if kind == VISUALS_KIND and visuals is not None:
            found[kind] = deepcopy(visuals)
            continue
        path = _template_path(base / f"{kind}.yaml")
        if not path.is_file():
            raise ProjectError(f"{path} is missing: the report template is incomplete; `spotultra catalog init` writes every file of the default")
        try:
            data = yaml.safe_load(path.read_text())
        except yaml.YAMLError as e:
            raise ProjectError(f"{path}: invalid YAML: {e}") from None
        if data is not None and not isinstance(data, dict):
            raise ProjectError(f"{path}: expected a mapping")
        found[kind] = data or {}
    found["assets"] = read_assets(base)
    if authoring:
        found["visual_authoring"] = read_visual_authoring(base.parent.parent)
    return found


def read_visual_authoring(folder: Path) -> dict:
    path = folder / VISUAL_AUTHORING_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing; `spotultra visual-catalog install` installs the visual authoring definitions")
    data = _authoring_mapping(path)
    if not isinstance(data.get("shared_slots"), dict) or not isinstance(data.get("visuals"), dict):
        raise ProjectError(f"{path}: visual authoring definitions need shared_slots and visuals mappings")
    result = {}
    for native, filename in data["visuals"].items():
        if not isinstance(native, str) or not isinstance(filename, str):
            raise ProjectError(f"{path}: each native visual must name its authoring YAML file")
        source = (path.parent / filename).resolve()
        if not source.is_relative_to(path.parent.resolve()) or not source.is_file():
            raise ProjectError(
                f"{path}: authoring file {filename!r} must exist inside the visual-authoring directory; "
                "`spotultra visual-catalog install` restores the installed definitions"
            )
        entry = _authoring_mapping(source)
        if entry.get("native") != native or not isinstance(entry.get("slots"), dict) or not isinstance(entry.get("palette"), dict):
            raise ProjectError(f"{source}: each visual needs its native identity, named authoring slots and a palette capability")
        slots = {**data["shared_slots"], **entry["slots"]}
        if any(
            not isinstance(name, str)
            or not isinstance(slot, dict)
            or not isinstance(slot.get("label"), str)
            or not isinstance(slot.get("target"), str)
            or not isinstance(slot.get("properties"), dict)
            for name, slot in slots.items()
        ):
            raise ProjectError(f"{source}: each authoring slot needs a label, target and properties mapping")
        result[native] = {**entry, "slots": slots}
    return deepcopy(result)


def _authoring_mapping(path: Path) -> dict:
    stat = path.stat()
    return _visual_authoring(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=256)
def _visual_authoring(path: str, modified: int, size: int) -> dict:
    try:
        data = yaml.load(Path(path).read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(f"{path}: cannot read visual authoring definitions: {error}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: visual authoring YAML must contain a mapping")
    return data


def read_assets(base: Path) -> dict[str, bytes]:
    home = _template_path(base / ASSETS_DIR)
    if not home.is_dir():
        return {}
    return {p.name: p.read_bytes() for p in sorted(home.iterdir()) if not p.name.startswith(".") and _template_path(p).is_file()}


def add_asset(folder: Path, source: str | Path, replace: bool = False) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(f"{path} not found")
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ProjectError(f"{path.name}: an asset is an image ({', '.join(IMAGE_SUFFIXES)})")
    home = _template_path(folder / ASSETS_DIR)
    home.mkdir(exist_ok=True)
    target = _template_path(storage.child_path(home, path.name))
    if target.exists() and not replace:
        raise ProjectError(f"{folder.name} already holds an asset called {path.name}; pass --replace to overwrite it")
    target.write_bytes(path.read_bytes())
    return {**touch_report_template(folder), "asset": path.name, "assets": sorted(read_assets(folder))}


def examples_home(root: Path) -> Path:
    return root / SETTINGS_DIR / EXAMPLES_DIR


def examples(root: Path) -> list[dict]:
    path = examples_home(root) / EXAMPLES_MANIFEST
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except ValueError as e:
        raise ProjectError(f"{path}: invalid JSON: {e}") from None
    return list(data.get("images") or []) if isinstance(data, dict) else []


def add_example(root: Path, source: str | Path) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(f"{path} not found")
    if path.suffix.lower() not in EXAMPLE_SUFFIXES:
        raise ProjectError(f"{path.name}: an example is an image ({', '.join(EXAMPLE_SUFFIXES)})")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    home = examples_home(root)
    with storage.lock(home / EXAMPLES_LOCKS_DIR / "manifest.lock"):
        listed = examples(root)
        same = next((e for e in listed if e.get("sha256") == digest), None)
        if same:
            raw = example_raw(root, same)
            restored = not raw.is_file()
            if restored:
                storage.atomic_write(raw, data)
            return {**same, "already_stored": True, "raw_restored": restored, "examples": listed}
        entry = {"example": str(uuid.uuid4()), "extension": path.suffix.lower(), "sha256": digest, "shared_utc": _now()}
        raw = example_raw(root, entry)
        try:
            storage.atomic_write(raw, data)
            listed = [*listed, entry]
            storage.atomic_json(home / EXAMPLES_MANIFEST, {"images": listed})
        except BaseException:
            try:
                committed = any(e.get("example") == entry["example"] for e in examples(root))
            except (OSError, ProjectError):
                committed = True
            if not committed:
                raw.unlink(missing_ok=True)
            raise
    return {**entry, "examples": listed}


def example_raw(root: Path, entry: dict) -> Path:
    return examples_home(root) / EXAMPLES_RAW_DIR / f"{entry['example']}{entry['extension']}"


def example_stage(root: Path, example: str) -> Path:
    return examples_home(root) / EXAMPLES_STAGE_DIR / example


def remove_asset(folder: Path, name: str, used_by: list[str]) -> dict:
    home = _template_path(folder / ASSETS_DIR)
    target = _template_path(storage.child_path(home, name))
    if not target.is_file():
        raise ProjectError(f"{folder.name} holds no asset called {name}; it holds {', '.join(sorted(read_assets(folder))) or 'none'}")
    if used_by:
        raise ProjectError(f"{name} is named by {', '.join(used_by)}; set those to none first")
    target.unlink()
    return {**touch_report_template(folder), "removed": name, "assets": sorted(read_assets(folder))}


def naming_path(root: Path) -> Path:
    return root / SETTINGS_DIR / NAMING_FILE


def host_os() -> str:
    return HOST_SYSTEMS.get(platform.system(), platform.system().lower())


def read(root: str | Path) -> dict:
    marker = Path(root) / SCAFFOLD_FILE
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{marker}: unreadable scaffold: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("scaffold_version"), int):
        raise ProjectError(f"{marker}: expected a scaffold with scaffold_version")
    return data


def set_tenant(root: Path, tenant_id: str) -> dict:
    with storage.lock(root / ".scaffold.lock"):
        data = read(root)
        data["tenant_id"] = tenant_id
        storage.atomic_json(root / SCAFFOLD_FILE, data)
    return data


def find(start: str | Path) -> Path | None:
    here = Path(start).expanduser().resolve()
    for candidate in (here, *here.parents):
        if (candidate / SCAFFOLD_FILE).is_file():
            return candidate
        if (candidate / CATALOG_DIR / SCAFFOLD_FILE).is_file():
            return candidate / CATALOG_DIR
    return None


def resolve(explicit: str | Path | None = None, start: str | Path | None = None, required: bool = True, remember: bool = True) -> Path | None:
    for candidate in (explicit, os.environ.get(CATALOG_ENV)):
        if candidate:
            root = Path(candidate).expanduser().resolve()
            if not (root / SCAFFOLD_FILE).is_file():
                raise ProjectError(f"{root} is not a SpotUltra catalog ({SCAFFOLD_FILE} missing): {ASK}")
            return _seen(root) if remember else root
    found = find(start or Path.cwd())
    if found:
        return _seen(found) if remember else found
    present, gone = known()
    if present:
        return present[0]
    if not required:
        return None
    missing = f" (remembered but no longer present: {', '.join(str(p) for p in gone)})" if gone else ""
    raise ProjectError(f"no SpotUltra catalog found{missing}: {ASK}")


def _seen(root: Path) -> Path:
    if root not in known()[0]:
        remember(root)
    return root


def mapping(root: Path) -> dict:
    path = root / DATA_SOURCES_DIR / MAPPING_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable: {e}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected an object of data-source-id to connections")
    return data


def write_mapping(root: Path, data: dict) -> None:
    (root / DATA_SOURCES_DIR / MAPPING_FILE).write_text(json.dumps(data, indent=1) + "\n")


def usable_connections(root: Path, data_source_id: str, entries: dict | None = None) -> list[str]:
    tenant = read(root).get("tenant_id")
    held = ((mapping(root) if entries is None else entries).get(data_source_id) or {}).get("connections") or {}
    return list(held.get(tenant) or []) if tenant else []


def root_for(project_dir: Path, requirement: str | None = None) -> Path | None:
    try:
        root = resolve(None, project_dir) if requirement else find(project_dir)
    except ProjectError:
        return None
    if root is None or not (requirement or root.resolve() in project_dir.resolve().parents):
        return None
    return root


def root_of(project_dir: Path, requirement: str | None = None) -> Path:
    root = root_for(project_dir, requirement)
    if root is None:
        raise ProjectError(
            f"{project_dir} is not in a SpotUltra catalog: a project lives inside the catalog's {PROJECTS_DIR}/ tree, "
            f"where `spotultra init --requirement <id>` creates it; `spotultra catalog` says where the catalog is"
        )
    return root


def naming(root: Path) -> dict:
    path = naming_path(root)
    if not path.is_file():
        raise ProjectError(f"{path} is missing: the catalog has no naming convention; `spotultra catalog init` writes it, with SpotUltra's default")
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise ProjectError(f"{path}: invalid YAML: {e}") from None
    return _naming(data, path)


def naming_default() -> dict:
    path = settings_source() / NAMING_FILE
    if not path.exists():
        raise ProjectError(f"naming convention missing: {path}")
    return _naming(yaml.safe_load(path.read_text()), path)


def _naming(data, path: Path) -> dict:
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a mapping of {', '.join(NAMING_KINDS)} to name patterns")
    out = {}
    for kind, pattern in data.items():
        if kind not in NAMING_KINDS:
            raise ProjectError(f"{path}: unknown kind {kind!r}; the kinds are {', '.join(NAMING_KINDS)}")
        if not isinstance(pattern, str) or "{name}" not in pattern:
            raise ProjectError(f"{path}: {kind} must be a text pattern containing {{name}}, the project name")
        out[kind] = pattern
    missing = [kind for kind in NAMING_KINDS if kind not in out]
    if missing:
        raise ProjectError(f"{path}: every kind needs a pattern; missing {', '.join(missing)}")
    return out


def inventory(root: Path) -> dict:
    try:
        data = json.loads((root / INVENTORY_FILE).read_text())
    except (OSError, ValueError):
        data = {}
    deployed = data.get("deployed") if isinstance(data, dict) else None
    return {"deployed": [e for e in deployed if isinstance(e, dict)] if isinstance(deployed, list) else []}


def owns_project(root: Path, project_dir: Path) -> bool:
    return (root / PROJECTS_DIR).resolve() in project_dir.resolve().parents


def record_deployment(root: Path, project_dir: Path, item_type: str, name: str, values: dict, requirement: str | None = None) -> dict:
    data = inventory(root)
    project = str(project_dir.resolve().relative_to(root.resolve())) if owns_project(root, project_dir) else str(project_dir.resolve())
    entry = next((e for e in data["deployed"] if (e.get("project"), e.get("type"), e.get("name")) == (project, item_type, name)), None)
    if entry is None:
        entry = {"project": project, "type": item_type, "name": name}
        data["deployed"].append(entry)
    if requirement:
        entry["requirement"] = requirement
    entry.update({k: values[k] for k in INVENTORY_KEYS if values.get(k) is not None})
    entry["recorded_utc"] = _now()
    _write_inventory(root, data)
    return entry


def forget_deployment(root: Path, workspace_id: str, item_id: str) -> list[dict]:
    data = inventory(root)
    gone = [e for e in data["deployed"] if e.get("workspace_id") == workspace_id and e.get("item_id") == item_id]
    if gone:
        data["deployed"] = [e for e in data["deployed"] if e not in gone]
        _write_inventory(root, data)
    return gone


def _write_inventory(root: Path, data: dict) -> None:
    (root / INVENTORY_FILE).write_text(json.dumps(data, indent=1) + "\n")


def deployed_model(project_dir: Path) -> tuple[str | None, str | None]:
    settings = _yaml(project_dir / "spotultra.yaml")
    workspace = str(settings["workspace"]) if settings.get("workspace") else None
    try:
        state = json.loads((project_dir / ".spotultra" / "state.json").read_text())
    except (OSError, ValueError):
        state = {}
    deployed = [
        k.split(":", 1)[1]
        for k, v in state.items()
        if k.startswith("SemanticModel:") and isinstance(v, dict) and v.get("item_id") and not k.endswith(" Discovery")
    ]
    if deployed:
        return deployed[0], workspace
    declared = _yaml(project_dir / "model.yaml").get("name")
    return (str(declared) if declared else None), workspace


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def status(root: Path) -> dict:
    scaffold = read(root)
    counts = {name: sum(1 for p in (root / name).iterdir() if p.is_dir()) if (root / name).is_dir() else None for name in DIRS}
    data_sources = root / DATA_SOURCES_DIR
    counts[DATA_SOURCES_DIR] = sum(1 for p in data_sources.iterdir() if p.is_dir() and (p / "data-source.json").is_file()) if data_sources.is_dir() else None
    deployed = len(inventory(root)["deployed"]) if (root / INVENTORY_FILE).is_file() else None
    missing = [name for name, n in counts.items() if n is None]
    return {
        "catalog": str(root),
        "scaffold_version": scaffold["scaffold_version"],
        "current_version": SCAFFOLD_VERSION,
        "tenant_id": scaffold.get("tenant_id"),
        "counts": {name: n for name, n in counts.items() if n is not None},
        "deployed": deployed,
        **({"missing": missing} if missing else {}),
    }


def remember(root: Path) -> Path:
    pointer = _pointer_path()
    with storage.lock(pointer.with_name(f".{pointer.name}.lock")):
        data = _pointer_data()
        legacy = (
            [{"catalog": data["catalog"], "remembered_utc": data.get("remembered_utc")}]
            if isinstance(data.get("catalog"), str) and not data.get(KNOWN_KEY)
            else []
        )
        entries = [e for e in [*(data.get(KNOWN_KEY) or []), *legacy] if isinstance(e, dict) and e.get("catalog") != str(root)]
        entries.insert(0, {"catalog": str(root), "remembered_utc": _now()})
        storage.atomic_json(pointer, {"catalog": str(root), KNOWN_KEY: entries})
    return pointer


def known() -> tuple[list[Path], list[Path]]:
    data = _pointer_data()
    paths = [Path(e["catalog"]) for e in data.get(KNOWN_KEY) or [] if isinstance(e, dict) and isinstance(e.get("catalog"), str)]
    current = data.get("catalog")
    if isinstance(current, str) and Path(current) not in paths:
        paths.insert(0, Path(current))
    present = [p for p in paths if (p / SCAFFOLD_FILE).is_file()]
    return present, [p for p in paths if p not in present]


def _pointer_data() -> dict:
    try:
        data = json.loads(_pointer_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pointer_path() -> Path:
    return Path(config.get("auth", "home")).expanduser() / POINTER_FILE


def readme() -> str:
    path = config.data_root() / "scaffold" / TEMPLATE_FILE
    if not path.exists():
        raise ProjectError(f"scaffold text missing: {path}")
    return path.read_text()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
