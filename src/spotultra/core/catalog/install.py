import json
import shutil
import uuid
from pathlib import Path

import yaml

from ... import config, textfiles, yamltext
from ...errors import ProjectError
from .. import storage
from . import content, layout, logos, packaged, records, roots


def create(force: bool = False) -> dict:
    root = roots.catalog_folder()
    marker = root / layout.SCAFFOLD_FILE
    names = layout.exchange_names()
    keys = names["scaffold"]
    if root.exists() and any(root.iterdir()) and not marker.exists() and not force:
        raise ProjectError(layout.messages("install")["not_empty"].format(root=root))
    if marker.exists() and not force:
        return complete(root)
    for name in layout.DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    scaffold = {keys["scaffold_version"]: layout.SCAFFOLD_VERSION, keys["created_utc"]: _created(marker) or config.now()}
    storage.atomic_json(marker, scaffold)
    _recorded(root)
    refresh(root)
    write_settings(root, force)
    write_profiling(root)
    return {names["catalog_report"]["catalog"]: str(root), **scaffold}


def complete(root: Path) -> dict:
    before = _files(root)
    for name in layout.DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    _recorded(root)
    refreshed = [str(p) for p in refresh(root) if p in before]
    keys = write_settings(root)
    write_profiling(root)
    report = layout.exchange_names()["catalog_report"]
    added = [str(p) for p in sorted(_files(root) - before)] + keys
    return {report["catalog"]: str(root), **roots.read(root), report["added"]: added, report["refreshed"]: refreshed}


def _created(marker: Path) -> str | None:
    try:
        return roots.read(marker.parent).get(layout.exchange_names()["scaffold"]["created_utc"])
    except ProjectError:
        return None


def _ours(root: Path) -> dict[Path, bytes]:
    source, home = packaged.profiling_source(), root / layout.PROFILING_DIR
    files = [source / layout.README_FILE, *sorted(p for p in (source / layout.PROFILING_SHIPPED_DIR).iterdir() if p.is_file())]
    return {home / p.relative_to(source): p.read_bytes() for p in files}


def stale(root: Path) -> list[Path]:
    ours, shipped = _ours(root), root / layout.PROFILING_DIR / layout.PROFILING_SHIPPED_DIR
    extra = sorted(p for p in shipped.iterdir() if p not in ours) if shipped.is_dir() else []
    return [p for p, content in ours.items() if not p.is_file() or p.read_bytes() != content] + extra


def refresh(root: Path) -> list[Path]:
    ours, readme = _ours(root), root / layout.README_FILE
    found = stale(root) + ([readme] if not readme.is_file() or textfiles.read(readme) != roots.readme() else [])
    for path in found:
        if path == readme:
            storage.atomic_text(path, roots.readme())
        elif path in ours:
            storage.atomic_write(path, ours[path])
        elif path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    return found


def _files(root: Path) -> set[Path]:
    return {p for home in (root, records.report_templates_dir(root)) for p in home.rglob("*") if p.is_file()}


def _recorded(root: Path) -> None:
    names = layout.exchange_names()
    for path, empty in ((root / layout.INVENTORY_FILE, {names["inventory"]["deployed"]: []}), (root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE, {})):
        if not path.exists():
            storage.atomic_json(path, empty)


def write_settings(root: Path, force: bool = False) -> list[str]:
    source, settings = packaged.settings_source(), root / layout.SETTINGS_DIR
    templates = source / layout.REPORT_TEMPLATES_DIR
    authoring = source / Path(layout.VISUAL_AUTHORING_FILE).parent
    added = []
    for shipped in sorted(p for p in source.rglob("*") if p.is_file() and templates not in p.parents and authoring not in p.parents):
        target = settings / shipped.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
        elif target.suffix == shipped.suffix == layout.SETTINGS_SUFFIX:
            added += _fill(shipped, target)
    added += write_visual_authoring(root, force)
    write_report_templates(root, force)
    return added


def _fill(shipped: Path, target: Path) -> list[str]:
    try:
        held = yamltext.read(target)
    except yaml.YAMLError:
        return []
    given = yamltext.read(shipped)
    if not isinstance(held, dict) or not isinstance(given, dict):
        return []
    missing = _missing(given, held)
    if missing:
        storage.atomic_text(target, yaml.safe_dump(held, sort_keys=False, allow_unicode=True, width=float("inf")))
    texts = layout.messages("install")
    return [texts["added_key"].format(path=target, key=texts["key_separator"].join(key)) for key in missing]


def _missing(shipped: dict, held: dict, within: tuple = ()) -> list[tuple]:
    found = []
    for key, value in shipped.items():
        if key not in held:
            held[key] = value
            found.append((*within, str(key)))
        elif isinstance(value, dict) and isinstance(held[key], dict):
            found += _missing(value, held[key], (*within, str(key)))
    return found


def write_profiling(root: Path) -> Path:
    home = root / layout.PROFILING_DIR
    user = home / layout.PROFILING_USER_DIR
    user.mkdir(parents=True, exist_ok=True)
    if not (user / layout.PROFILING_MANIFEST).exists():
        storage.atomic_json(user / layout.PROFILING_MANIFEST, {layout.exchange_names()["profiling_manifest"]["connectors"]: {}})
    return home


def migrate_visual_authoring(root: Path) -> Path:
    home = content.visual_authoring_dir(root)
    legacy = root / layout.SETTINGS_DIR / Path(layout.VISUAL_AUTHORING_FILE).parent
    if legacy.exists():
        if home.exists():
            raise ProjectError(layout.messages("install")["authoring_locations"].format(legacy=legacy, capabilities=home))
        home.parent.mkdir(parents=True, exist_ok=True)
        legacy.rename(home)
    return home


def write_visual_authoring(root: Path, force: bool = False) -> list[str]:
    home = migrate_visual_authoring(root)
    source = packaged.settings_source() / Path(layout.VISUAL_AUTHORING_FILE).parent
    added = []
    for shipped in sorted(p for p in source.rglob("*") if p.is_file()):
        target = home / shipped.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
        elif target.suffix == shipped.suffix == layout.SETTINGS_SUFFIX:
            added += _fill(shipped, target)
    return added


def write_report_templates(root: Path, force: bool = False) -> Path:
    templates = records.report_templates_dir(root)
    legacy = root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR
    if legacy.exists():
        if templates.exists():
            raise ProjectError(layout.messages("install")["template_locations"].format(legacy=legacy, templates=templates))
        templates.parent.mkdir(parents=True, exist_ok=True)
        legacy.rename(templates)
    index = templates / layout.REPORT_TEMPLATES_FILE
    write_palette_baseline(root, force)
    logos.write_logos(root, force)
    if index.is_file() and not force:
        return templates
    template_id = _shipped_id(templates) or str(uuid.uuid4())
    folder = templates / template_id
    folder.mkdir(parents=True, exist_ok=True)
    shipped = packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.DEFAULT_TEMPLATE
    for kind in layout.TEMPLATE_FILES:
        target = folder / f"{kind}.yaml"
        if kind == layout.VISUALS_KIND:
            textfiles.write(target, yaml.safe_dump(packaged.catalog_vocabulary(), sort_keys=False, default_flow_style=None, width=float("inf")))
        else:
            textfiles.copy(shipped / target.name, target)
    (folder / layout.ASSETS_DIR).mkdir(exist_ok=True)
    now = config.now()
    created = now
    keys = layout.exchange_names()["template_record"]
    if (folder / layout.TEMPLATE_RECORD).is_file():
        try:
            created = str(json.loads(storage.read_shared(folder / layout.TEMPLATE_RECORD)).get(keys["created_utc"]) or now)
        except ValueError:
            created = now
    record = {keys["report_template"]: template_id, keys["name"]: layout.DEFAULT_TEMPLATE, keys["created_utc"]: created, keys["modified_utc"]: now}
    storage.atomic_json(folder / layout.TEMPLATE_RECORD, record)
    current = records.default_id(index) if index.is_file() else None
    if not (current and (templates / current / layout.TEMPLATE_RECORD).is_file()):
        storage.atomic_json(index, {layout.exchange_names()["template_index"]["default"]: template_id})
    return templates


def write_palette_baseline(root: Path, force: bool = False) -> None:
    path = records.report_templates_dir(root) / layout.PALETTE_BASELINE_FILE
    if path.is_file() and not force:
        return
    theme = yamltext.read(packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.DEFAULT_TEMPLATE / f"{layout.THEME_KIND}.yaml")
    baseline = {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    storage.atomic_text(path, yaml.safe_dump(baseline, sort_keys=False))


def _shipped_id(templates: Path) -> str | None:
    if not templates.is_dir():
        return None
    name = layout.exchange_names()["template_record"]["name"]
    for home in sorted(p for p in templates.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / layout.TEMPLATE_RECORD).is_file()):
        try:
            if json.loads(storage.read_shared(home / layout.TEMPLATE_RECORD)).get(name) == layout.DEFAULT_TEMPLATE:
                return home.name
        except ValueError:
            continue
    return None
