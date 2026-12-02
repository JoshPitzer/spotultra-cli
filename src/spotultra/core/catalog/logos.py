import json
from pathlib import Path

from ... import config, textfiles
from ...errors import ProjectError
from .. import storage
from . import layout, packaged, records


def logos_dir(root: Path) -> Path:
    return records.report_templates_dir(root) / layout.LOGOS_DIR


def write_logos(root: Path, force: bool = False) -> Path:
    source, home = packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.LOGOS_DIR, logos_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    chosen = _default_logo_name(root) if force else None
    kept = chosen is not None and any(listed[layout.exchange_names()["logo_listing"]["logo"]] == chosen for listed in logos(root))
    for shipped in sorted(p for p in source.iterdir() if p.is_file() and not p.name.startswith(".")):
        target = home / shipped.name
        if not target.exists() or (force and not (kept and shipped.name == layout.DEFAULT_LOGO_FILE)):
            target.write_bytes(shipped.read_bytes())
    return home


def _default_logo_name(root: Path) -> str | None:
    index = logos_dir(root) / layout.DEFAULT_LOGO_FILE
    if not index.is_file():
        return None
    try:
        data = json.loads(textfiles.read(index))
    except ValueError as e:
        raise ProjectError(layout.invalid_json(index, e)) from None
    value = data.get("default") if isinstance(data, dict) else None
    return str(value) if value else None


def logos(root: Path) -> list[dict]:
    home, default = logos_dir(root), _default_logo_name(root)
    files = sorted(p for p in home.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in layout.IMAGE_SUFFIXES) if home.is_dir() else []
    keys = layout.exchange_names()["logo_listing"]
    return [{keys["logo"]: p.stem, keys["file"]: p.name, keys["default"]: p.stem == default} for p in files]


def default_logo(root: Path) -> Path:
    index = logos_dir(root) / layout.DEFAULT_LOGO_FILE
    name = _default_logo_name(root)
    if name is None:
        raise ProjectError(layout.messages("logos")["no_default"].format(index=index))
    keys = layout.exchange_names()["logo_listing"]
    found = [entry for entry in logos(root) if entry[keys["logo"]] == name]
    if not found:
        raise ProjectError(layout.messages("logos")["default_absent"].format(index=index, name=name, folder=index.parent))
    return index.parent / found[0][keys["file"]]


def add_logo(root: Path, source: str | Path, name: str | None = None, replace: bool = False) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(layout.not_found(path))
    if path.suffix.lower() not in layout.IMAGE_SUFFIXES:
        raise ProjectError(layout.messages("logos")["not_image"].format(name=path.name, suffixes=config.listed(layout.IMAGE_SUFFIXES)))
    name = (name or path.stem).strip()
    home = logos_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    target = storage.child_path(home, name, path.suffix.lower())
    keys = layout.exchange_names()["logo_listing"]
    held = [home / entry[keys["file"]] for entry in logos(root) if entry[keys["logo"]] == name]
    if held and not replace:
        raise ProjectError(layout.messages("logos")["held"].format(name=name))
    data = path.read_bytes()
    for old in held:
        old.unlink()
    target.write_bytes(data)
    if _default_logo_name(root) is None:
        storage.atomic_json(home / layout.DEFAULT_LOGO_FILE, {"default": name})
    return {keys["logo"]: name, keys["file"]: target.name, layout.exchange_names()["template_result"]["logos"]: logos(root)}


def logo(root: Path, name: str | None = None) -> Path:
    if not (name or "").strip():
        return default_logo(root)
    keys = layout.exchange_names()["logo_listing"]
    found = [entry for entry in logos(root) if entry[keys["logo"]] == name.strip()]
    if not found:
        known = config.listed(entry[keys["logo"]] for entry in logos(root)) or layout.messages("empty")["none"]
        raise ProjectError(layout.messages("logos")["unknown"].format(name=name, logos=known))
    return logos_dir(root) / found[0][keys["file"]]


def set_default_logo(root: Path, name: str) -> dict:
    chosen = logo(root, name)
    storage.atomic_json(logos_dir(root) / layout.DEFAULT_LOGO_FILE, {"default": chosen.stem})
    return {layout.exchange_names()["logo_listing"]["default"]: chosen.stem}
