from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

import yaml

from .. import config, datafiles
from ..errors import ProjectError
from .catalog import content as catalog_content
from .catalog import layout as catalog_layout
from .catalog import records as catalog_records
from .catalog import templates as catalog_templates

CATALOG_FILE = catalog_layout.VISUAL_CATALOG_FILE
EXTENSIONS_FILE = catalog_layout.NATIVE_EXTENSIONS_FILE


def mapping(path: Path) -> dict:
    try:
        data = yaml.load(path.read_text(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(_texts()["unreadable"].format(path=path, error=error)) from None
    if not isinstance(data, dict):
        raise ProjectError(_texts()["not_mapping"].format(path=path))
    return data


def definitions(path: Path, *, design_only: bool = False) -> dict:
    data = mapping(path)
    extension_path = path.with_name(EXTENSIONS_FILE)
    if not extension_path.is_file():
        return data
    extension = mapping(extension_path)
    if not design_only and extension.get("model", data.get("model")) != data.get("model"):
        raise ProjectError(_texts()["shared_model"])
    for key in ("vocabulary", "modes") if design_only else ("vocabulary", "modes", "assets", "report_defaults"):
        extra = extension.get(key) or {}
        if not isinstance(extra, dict) or not isinstance(data.get(key, {}), dict):
            raise ProjectError(_texts()["extension_mapping"].format(key=key))
        data[key] = {**(data.get(key) or {}), **extra}
    for key in ("visuals",) if design_only else ("visuals", "figures", "slicers", "components"):
        extra = extension.get(key) or []
        if not isinstance(extra, list) or not isinstance(data.get(key, []), list):
            raise ProjectError(_texts()["extension_list"].format(key=key))
        if extra:
            data[key] = [*(data.get(key) or []), *extra]
    return data


def registry(data: dict, visuals: dict) -> dict:
    vocabulary = data.get("vocabulary")
    if not isinstance(vocabulary, dict) or not vocabulary:
        raise ProjectError(_texts()["no_vocabulary"])
    result = deepcopy({**vocabulary, **visuals})
    for kind, entry in visuals.items():
        canonical = next((item for item in vocabulary.values() if item["visual"] == entry["visual"]), None)
        if canonical:
            roles = entry["roles"]
            result[kind]["roles"] = {**roles, **{name: role for name, role in canonical["roles"].items() if role not in roles.values()}}
    for entry in data.get("visuals", []):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not isinstance(entry.get("definition"), dict):
            raise ProjectError(_texts()["prebound_entries"])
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
        catalog_content.read_visual_authoring(catalog_content.visual_authoring_dir(root).parent) if authoring is None else authoring,
        {key: value for key, value in template["theme"]["fonts"].items() if key.startswith("family")},
    )


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["visual_vocabulary"]
