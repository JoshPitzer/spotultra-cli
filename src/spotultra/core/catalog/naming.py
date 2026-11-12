from pathlib import Path

import yaml

from ...errors import ProjectError
from . import layout, packaged


def naming_path(root: Path) -> Path:
    return root / layout.SETTINGS_DIR / layout.NAMING_FILE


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
    path = packaged.settings_source() / layout.NAMING_FILE
    if not path.exists():
        raise ProjectError(f"naming convention missing: {path}")
    return _naming(yaml.safe_load(path.read_text()), path)


def _naming(data, path: Path) -> dict:
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a mapping of {', '.join(layout.NAMING_KINDS)} to name patterns")
    out = {}
    for kind, pattern in data.items():
        if kind not in layout.NAMING_KINDS:
            raise ProjectError(f"{path}: unknown kind {kind!r}; the kinds are {', '.join(layout.NAMING_KINDS)}")
        if not isinstance(pattern, str) or "{name}" not in pattern:
            raise ProjectError(f"{path}: {kind} must be a text pattern containing {{name}}, the project name")
        out[kind] = pattern
    missing = [kind for kind in layout.NAMING_KINDS if kind not in out]
    if missing:
        raise ProjectError(f"{path}: every kind needs a pattern; missing {', '.join(missing)}")
    return out
