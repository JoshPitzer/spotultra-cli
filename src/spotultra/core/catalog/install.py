import json
import uuid
from pathlib import Path

import yaml

from ...errors import ProjectError
from .. import storage
from . import layout, logos, packaged, pointer, records, roots


def create(location: str | Path, tenant_id: str | None, force: bool = False) -> dict:
    parent = Path(location).expanduser().resolve()
    if not parent.is_dir():
        raise ProjectError(f"{parent} is not an existing directory; the catalog is created inside the location the user chose")
    root = parent / layout.CATALOG_DIR
    marker = root / layout.SCAFFOLD_FILE
    if marker.exists() and not force:
        raise ProjectError(
            f"{root} is already a SpotUltra catalog (scaffold version {roots.read(root)['scaffold_version']}); pass --force to rewrite its scaffold"
        )
    if root.exists() and any(root.iterdir()) and not marker.exists() and not force:
        raise ProjectError(f"{root} exists and is not empty; choose another location or pass --force")
    root.mkdir(exist_ok=True)
    for name in layout.DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    scaffold = {
        "scaffold_version": layout.SCAFFOLD_VERSION,
        "created_utc": layout.now(),
        "tenant_id": tenant_id,
        "os": roots.host_os(),
    }
    marker.write_text(json.dumps(scaffold, indent=1) + "\n")
    for path, empty in ((root / layout.INVENTORY_FILE, {"deployed": []}), (root / layout.DATA_SOURCES_DIR / layout.MAPPING_FILE, {})):
        if not path.exists() or force:
            path.write_text(json.dumps(empty, indent=1) + "\n")
    (root / layout.README_FILE).write_text(roots.readme())
    write_settings(root, force)
    pointer.remember(root)
    return {"catalog": str(root), **scaffold}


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
    now = layout.now()
    created = now
    if (folder / layout.TEMPLATE_RECORD).is_file():
        try:
            created = str(json.loads((folder / layout.TEMPLATE_RECORD).read_text()).get("created_utc") or now)
        except ValueError:
            created = now
    record = {"report_template": template_id, "name": layout.DEFAULT_TEMPLATE, "created_utc": created, "modified_utc": now}
    (folder / layout.TEMPLATE_RECORD).write_text(json.dumps(record, indent=1) + "\n")
    current = records.default_id(index) if index.is_file() else None
    if not (current and (templates / current / layout.TEMPLATE_RECORD).is_file()):
        index.write_text(json.dumps({"default": template_id}, indent=1) + "\n")
    return templates


def write_palette_baseline(root: Path, force: bool = False) -> None:
    path = root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR / layout.PALETTE_BASELINE_FILE
    if path.is_file() and not force:
        return
    theme = yaml.safe_load((packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.DEFAULT_TEMPLATE / "theme.yaml").read_text())
    baseline = {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    storage.atomic_text(path, yaml.safe_dump(baseline, sort_keys=False))


def _shipped_id(templates: Path) -> str | None:
    if not templates.is_dir():
        return None
    for home in sorted(p for p in templates.iterdir() if not p.name.startswith(".") and p.is_dir() and (p / layout.TEMPLATE_RECORD).is_file()):
        try:
            if json.loads((home / layout.TEMPLATE_RECORD).read_text()).get("name") == layout.DEFAULT_TEMPLATE:
                return home.name
        except ValueError:
            continue
    return None
