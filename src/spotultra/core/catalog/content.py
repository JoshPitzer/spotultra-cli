from copy import deepcopy
from functools import lru_cache
from pathlib import Path

import yaml

from ... import config
from ...errors import ProjectError
from .. import storage
from . import layout, records


def preview_dir(root: Path) -> Path:
    return root / layout.SETTINGS_DIR / layout.PREVIEW_DIR


def read_report_template(base: Path, authoring: bool = True, visuals: dict | None = None) -> dict:
    records.template_path(base)
    found = {}
    for kind in layout.TEMPLATE_FILES:
        if kind == layout.VISUALS_KIND and visuals is not None:
            found[kind] = deepcopy(visuals)
            continue
        path = records.template_path(base / f"{kind}.yaml")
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
    path = folder / layout.VISUAL_AUTHORING_FILE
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
    home = records.template_path(base / layout.ASSETS_DIR)
    if not home.is_dir():
        return {}
    return {p.name: p.read_bytes() for p in sorted(home.iterdir()) if not p.name.startswith(".") and records.template_path(p).is_file()}


def add_asset(folder: Path, source: str | Path, replace: bool = False) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(f"{path} not found")
    if path.suffix.lower() not in layout.IMAGE_SUFFIXES:
        raise ProjectError(layout.messages("content")["not_image"].format(name=path.name, suffixes=config.listed(layout.IMAGE_SUFFIXES)))
    home = records.template_path(folder / layout.ASSETS_DIR)
    home.mkdir(exist_ok=True)
    target = records.template_path(storage.child_path(home, path.name))
    if target.exists() and not replace:
        raise ProjectError(f"{folder.name} already holds an asset called {path.name}; pass --replace to overwrite it")
    target.write_bytes(path.read_bytes())
    return {**records.touch_report_template(folder), "asset": path.name, "assets": sorted(read_assets(folder))}


def remove_asset(folder: Path, name: str, used_by: list[str]) -> dict:
    home = records.template_path(folder / layout.ASSETS_DIR)
    target = records.template_path(storage.child_path(home, name))
    if not target.is_file():
        held = config.listed(sorted(read_assets(folder))) or layout.messages("empty")["none"]
        raise ProjectError(layout.messages("content")["no_asset"].format(folder=folder.name, name=name, assets=held))
    if used_by:
        raise ProjectError(layout.messages("content")["named_by"].format(name=name, users=config.listed(used_by)))
    target.unlink()
    return {**records.touch_report_template(folder), "removed": name, "assets": sorted(read_assets(folder))}


def report_template(root: Path) -> dict:
    return read_report_template(records.report_template_dir(root))
