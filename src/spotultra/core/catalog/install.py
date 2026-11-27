import json
import shutil
import uuid
from pathlib import Path

import yaml

from ... import config
from ...errors import ProjectError
from .. import storage
from . import layout, logos, packaged, records, roots


def create(force: bool = False) -> dict:
    root = roots.catalog_folder()
    marker = root / layout.SCAFFOLD_FILE
    names = layout.exchange_names()
    keys = names["scaffold"]
    if marker.exists() and not force:
        raise ProjectError(layout.messages("install")["already"].format(root=root, version=roots.read(root)[keys["scaffold_version"]]))
    if root.exists() and any(root.iterdir()) and not marker.exists() and not force:
        raise ProjectError(layout.messages("install")["not_empty"].format(root=root))
    for name in layout.DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    scaffold = {keys["scaffold_version"]: layout.SCAFFOLD_VERSION, keys["created_utc"]: config.now()}
    storage.atomic_json(marker, scaffold)
    for path, empty in ((root / layout.INVENTORY_FILE, {names["inventory"]["deployed"]: []}), (root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE, {})):
        if not path.exists() or force:
            storage.atomic_json(path, empty)
    (root / layout.README_FILE).write_text(roots.readme())
    write_settings(root, force)
    write_profiling(root, force)
    return {names["catalog_report"]["catalog"]: str(root), **scaffold}


def write_settings(root: Path, force: bool = False) -> Path:
    source, settings = packaged.settings_source(), root / layout.SETTINGS_DIR
    templates = source / layout.REPORT_TEMPLATES_DIR
    for shipped in sorted(p for p in source.rglob("*") if p.is_file() and templates not in p.parents):
        target = settings / shipped.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
    write_report_templates(root, force)
    return settings


def write_profiling(root: Path, force: bool = False) -> Path:
    source, home = packaged.profiling_source(), root / layout.PROFILING_DIR
    shipped = home / layout.PROFILING_SHIPPED_DIR
    packaged_files = [source / layout.README_FILE, *sorted(p for p in (source / layout.PROFILING_SHIPPED_DIR).iterdir() if p.is_file())]
    for packaged_file in packaged_files:
        target = home / packaged_file.relative_to(source)
        if force or not target.exists():
            storage.atomic_write(target, packaged_file.read_bytes())
    kept = {p.name for p in packaged_files}
    for stale in sorted(p for p in shipped.iterdir() if force and p.name not in kept):
        if stale.is_dir():
            shutil.rmtree(stale)
        else:
            stale.unlink()
    user = home / layout.PROFILING_USER_DIR
    user.mkdir(exist_ok=True)
    if not (user / layout.PROFILING_MANIFEST).exists():
        storage.atomic_json(user / layout.PROFILING_MANIFEST, {layout.exchange_names()["profiling_manifest"]["connectors"]: {}})
    return home


def write_report_templates(root: Path, force: bool = False) -> Path:
    templates = root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR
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
        if kind == layout.VISUALS_KIND:
            (folder / f"{kind}.yaml").write_text(yaml.safe_dump(packaged.catalog_vocabulary(), sort_keys=False, default_flow_style=None, width=float("inf")))
        else:
            (folder / f"{kind}.yaml").write_text((shipped / f"{kind}.yaml").read_text())
    (folder / layout.ASSETS_DIR).mkdir(exist_ok=True)
    now = config.now()
    created = now
    keys = layout.exchange_names()["template_record"]
    if (folder / layout.TEMPLATE_RECORD).is_file():
        try:
            created = str(json.loads((folder / layout.TEMPLATE_RECORD).read_text()).get(keys["created_utc"]) or now)
        except ValueError:
            created = now
    record = {keys["report_template"]: template_id, keys["name"]: layout.DEFAULT_TEMPLATE, keys["created_utc"]: created, keys["modified_utc"]: now}
    storage.atomic_json(folder / layout.TEMPLATE_RECORD, record)
    current = records.default_id(index) if index.is_file() else None
    if not (current and (templates / current / layout.TEMPLATE_RECORD).is_file()):
        storage.atomic_json(index, {layout.exchange_names()["template_index"]["default"]: template_id})
    return templates


def write_palette_baseline(root: Path, force: bool = False) -> None:
    path = root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR / layout.PALETTE_BASELINE_FILE
    if path.is_file() and not force:
        return
    theme = yaml.safe_load((packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.DEFAULT_TEMPLATE / f"{layout.THEME_KIND}.yaml").read_text())
    baseline = {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    storage.atomic_text(path, yaml.safe_dump(baseline, sort_keys=False))


def _shipped_id(templates: Path) -> str | None:
    if not templates.is_dir():
        return None
    for home in sorted(p for p in templates.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / layout.TEMPLATE_RECORD).is_file()):
        try:
            if json.loads((home / layout.TEMPLATE_RECORD).read_text()).get(layout.exchange_names()["template_record"]["name"]) == layout.DEFAULT_TEMPLATE:
                return home.name
        except ValueError:
            continue
    return None
