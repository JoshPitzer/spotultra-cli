import json
from pathlib import Path

from ... import config
from ...errors import ProjectError
from .. import storage
from . import layout, packaged


def logos_dir(root: Path) -> Path:
    return root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR / layout.LOGOS_DIR


def write_logos(root: Path, force: bool = False) -> Path:
    source, home = packaged.settings_source() / layout.REPORT_TEMPLATES_DIR / layout.LOGOS_DIR, logos_dir(root)
    home.mkdir(parents=True, exist_ok=True)
    for shipped in sorted(p for p in source.iterdir() if p.is_file() and not p.name.startswith(".")):
        target = home / shipped.name
        if not target.exists() or force:
            target.write_bytes(shipped.read_bytes())
    return home


def _default_logo_name(root: Path) -> str | None:
    index = logos_dir(root) / layout.DEFAULT_LOGO_FILE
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
    files = sorted(p for p in home.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in layout.IMAGE_SUFFIXES) if home.is_dir() else []
    return [{"logo": p.stem, "file": p.name, "default": p.stem == default} for p in files]


def default_logo(root: Path) -> Path:
    index = logos_dir(root) / layout.DEFAULT_LOGO_FILE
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
    if path.suffix.lower() not in layout.IMAGE_SUFFIXES:
        raise ProjectError(layout.messages("logos")["not_image"].format(name=path.name, suffixes=config.listed(layout.IMAGE_SUFFIXES)))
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
        storage.atomic_json(home / layout.DEFAULT_LOGO_FILE, {"default": name})
    return {"logo": name, "file": target.name, "logos": logos(root)}


def logo(root: Path, name: str | None = None) -> Path:
    if not (name or "").strip():
        return default_logo(root)
    found = [entry for entry in logos(root) if entry["logo"] == name.strip()]
    if not found:
        known = config.listed(entry[layout.exchange_names()["logo_listing"]["logo"]] for entry in logos(root)) or layout.messages("empty")["none"]
        raise ProjectError(layout.messages("logos")["unknown"].format(name=name, logos=known))
    return logos_dir(root) / found[0]["file"]


def set_default_logo(root: Path, name: str) -> dict:
    chosen = logo(root, name)
    storage.atomic_json(logos_dir(root) / layout.DEFAULT_LOGO_FILE, {"default": chosen.stem})
    return {"default": chosen.stem}
