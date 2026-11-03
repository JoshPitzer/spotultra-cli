import os
from functools import cache
from pathlib import Path

import yaml

from .errors import ConfigError


def data_root() -> Path:
    configured = os.environ.get("SPOTULTRA_DATA_ROOT")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parent / "data"


@cache
def settings() -> dict:
    shipped = data_root() / "config" / "settings.yaml"
    if not shipped.exists():
        raise ConfigError(f"settings not found: {shipped} (set SPOTULTRA_DATA_ROOT)")
    merged = yaml.safe_load(shipped.read_text()) or {}
    override = os.environ.get("SPOTULTRA_CONFIG")
    if override:
        for section, values in (yaml.safe_load(Path(override).expanduser().read_text()) or {}).items():
            merged.setdefault(section, {}).update(values or {})
    return merged


def get(section: str, key: str) -> str:
    env = os.environ.get(f"SPOTULTRA_{section}_{key}".upper())
    if env:
        return env
    value = (settings().get(section) or {}).get(key)
    if value in (None, ""):
        raise ConfigError(f"setting {section}.{key} is not configured")
    return str(value)


def section(name: str) -> dict:
    return dict(settings().get(name) or {})
