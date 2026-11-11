import os
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import cache
from pathlib import Path

import yaml

from .errors import ConfigError

_scoped: ContextVar[dict | None] = ContextVar("spotultra_settings", default=None)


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
    scoped = (_scoped.get() or {}).get(section, {})
    if key in scoped:
        value = scoped[key]
        if value in (None, ""):
            raise ConfigError(f"setting {section}.{key} is not configured")
        return str(value)
    env = os.environ.get(f"SPOTULTRA_{section}_{key}".upper())
    if env:
        return env
    value = (settings().get(section) or {}).get(key)
    if value in (None, ""):
        raise ConfigError(f"setting {section}.{key} is not configured")
    return str(value)


def section(name: str) -> dict:
    return {**(settings().get(name) or {}), **(_scoped.get() or {}).get(name, {})}


@contextmanager
def scope(values: dict):
    if not isinstance(values, dict) or any(not isinstance(name, str) or not isinstance(items, dict) for name, items in values.items()):
        raise ConfigError("scoped settings must map section names to mappings")
    current = deepcopy(_scoped.get() or {})
    for name, items in values.items():
        current.setdefault(name, {}).update(deepcopy(items))
    token = _scoped.set(current)
    try:
        yield
    finally:
        _scoped.reset(token)
