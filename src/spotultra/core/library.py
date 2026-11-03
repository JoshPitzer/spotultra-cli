from functools import cache

import yaml

from ..config import data_root
from ..errors import ConfigError


def _read(relative: str):
    path = data_root() / "library" / relative
    if not path.exists():
        raise ConfigError(f"library file not found: {path}")
    return yaml.safe_load(path.read_text())


@cache
def sources() -> dict[str, dict]:
    folder = data_root() / "library" / "sources"
    return {f.stem: yaml.safe_load(f.read_text()) for f in sorted(folder.glob("*.yaml"))}


@cache
def visuals() -> dict[str, dict]:
    return _read("visuals.yaml")


@cache
def theme() -> dict:
    return _read("theme.yaml")


@cache
def rules() -> dict:
    return _read("rules.yaml") or {}
