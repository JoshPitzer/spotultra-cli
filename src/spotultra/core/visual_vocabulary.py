from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..errors import ProjectError
from .catalog import content as catalog_content
from .catalog import layout as catalog_layout
from .catalog import records as catalog_records
from .catalog import templates as catalog_templates

CATALOG_FILE = "visual-catalog.yaml"
EXTENSIONS_FILE = "native-extensions.yaml"


def mapping(path: Path) -> dict:
    try:
        data = yaml.load(path.read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(f"{path}: cannot read catalog YAML: {error}; catalog init installs it") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a catalog mapping")
    return data


def definitions(path: Path, *, design_only: bool = False) -> dict:
    data = mapping(path)
    extension_path = path.with_name(EXTENSIONS_FILE)
    if not extension_path.is_file():
        return data
    extension = mapping(extension_path)
    if not design_only and extension.get("model", data.get("model")) != data.get("model"):
        raise ProjectError("native catalog extensions must use the same shared model")
    for key in ("vocabulary", "modes") if design_only else ("vocabulary", "modes", "assets", "report_defaults"):
        extra = extension.get(key) or {}
        if not isinstance(extra, dict) or not isinstance(data.get(key, {}), dict):
            raise ProjectError(f"native catalog extension {key} must be a mapping")
        data[key] = {**(data.get(key) or {}), **extra}
    for key in ("visuals",) if design_only else ("visuals", "figures", "slicers", "components"):
        extra = extension.get(key) or []
        if not isinstance(extra, list) or not isinstance(data.get(key, []), list):
            raise ProjectError(f"native catalog extension {key} must be a list")
        if extra:
            data[key] = [*(data.get(key) or []), *extra]
    return data


def registry(data: dict, visuals: dict) -> dict:
    vocabulary = data.get("vocabulary")
    if not isinstance(vocabulary, dict) or not vocabulary:
        raise ProjectError("the prebound visual catalog needs its declared native vocabulary")
    result = deepcopy({**vocabulary, **visuals})
    for kind, entry in visuals.items():
        canonical = next((item for item in vocabulary.values() if item["visual"] == entry["visual"]), None)
        if canonical:
            roles = entry["roles"]
            result[kind]["roles"] = {**roles, **{name: role for name, role in canonical["roles"].items() if role not in roles.values()}}
    for entry in data.get("visuals", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not isinstance(entry.get("definition"), dict):
            raise ProjectError("prebound visuals entries need ids and definitions")
        canonical = next((vocabulary[key] for key in entry["definition"] if key in vocabulary), None)
        if canonical is not None:
            result.setdefault(entry["id"], deepcopy(canonical))
    return result


@dataclass(frozen=True)
class DesignCatalog:
    vocabulary: dict
    registry: dict
    modes: dict
    authoring: dict
    fonts: dict


def read(root: Path, template: dict | None = None) -> DesignCatalog:
    if template is None:
        with catalog_templates.template_lock(root):
            folder = catalog_records.report_template_dir(root)
            template = {kind: mapping(folder / f"{kind}.yaml") for kind in ("visuals", "rules", "theme")}
    data = definitions(catalog_content.preview_dir(root) / CATALOG_FILE, design_only=True)
    merged = registry(data, template["visuals"])
    authoring = template.get("visual_authoring")
    return DesignCatalog(
        data["vocabulary"],
        merged,
        {**(data.get("modes") or {}), **template["rules"]["slicers"]["modes"]},
        catalog_content.read_visual_authoring(root / catalog_layout.SETTINGS_DIR) if authoring is None else authoring,
        {key: value for key, value in template["theme"]["fonts"].items() if key.startswith("family")},
    )
