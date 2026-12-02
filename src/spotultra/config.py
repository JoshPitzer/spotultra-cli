import os
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

import yaml

from . import datafiles
from .errors import ConfigError

INSTALL_SECTION = "auth"
INSTALL_HOME = "home"
INSTALL_FILE = "settings"
TIME_FORMAT = "time_format"
_scoped: ContextVar[dict | None] = ContextVar("spotultra_settings", default=None)


def workspace_override() -> str | None:
    return os.environ.get("SPOTULTRA_WORKSPACE")


def data_root() -> Path:
    configured = os.environ.get("SPOTULTRA_DATA_ROOT")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parent / "data"


def settings() -> dict:
    path = installed(_shipped())
    return _settings(str(path), path.stat().st_mtime_ns if path.is_file() else None, os.environ.get("SPOTULTRA_CONFIG"))


def clear() -> None:
    _shipped.cache_clear()
    _settings.cache_clear()


@cache
def _shipped() -> dict:
    shipped = data_root().joinpath(*datafiles.CONFIG_SETTINGS)
    if not shipped.exists():
        raise ConfigError(f"settings not found: {shipped} (set SPOTULTRA_DATA_ROOT)")
    return yaml.safe_load(shipped.read_text()) or {}


@cache
def _settings(path: str, stamp: int | None, override: str | None) -> dict:
    merged = deepcopy(_shipped())
    _merge(merged, Path(path))
    if override:
        _merge(merged, Path(override).expanduser())
    return merged


def installed(merged: dict | None = None) -> Path:
    home = (merged or _shipped()).get(INSTALL_SECTION) or {}
    folder = os.environ.get(_env(INSTALL_SECTION, INSTALL_HOME)) or home.get(INSTALL_HOME)
    return Path(str(folder)).expanduser() / str(home.get(INSTALL_FILE))


def _merge(merged: dict, path: Path) -> None:
    if not path.is_file():
        return
    for section, values in (yaml.safe_load(path.read_text()) or {}).items():
        merged.setdefault(section, {}).update(values or {})


def _env(section: str, key: str) -> str:
    return f"SPOTULTRA_{section}_{key}".upper()


def overriding(section: str, key: str) -> tuple[str, str] | None:
    name = _env(section, key)
    if os.environ.get(name):
        return name, os.environ[name]
    override = os.environ.get("SPOTULTRA_CONFIG")
    if not override:
        return None
    path = Path(override).expanduser()
    try:
        held = yaml.safe_load(path.read_text()) if path.is_file() else None
    except (OSError, yaml.YAMLError):
        return None
    value = ((held or {}).get(section) or {}).get(key) if isinstance(held, dict) and isinstance(held.get(section) or {}, dict) else None
    return (str(path), str(value)) if value not in (None, "") else None


def record(section: str, key: str, value: str) -> Path:
    path = installed()
    try:
        held = (yaml.safe_load(path.read_text()) if path.is_file() else None) or {}
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(_texts()["unreadable"].format(path=path, error=error)) from None
    if not isinstance(held, dict) or not isinstance(held.get(section) or {}, dict):
        raise ConfigError(_texts()["not_mapping"].format(path=path, section=section))
    held[section] = {**(held.get(section) or {}), key: value}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(yaml.safe_dump(held, sort_keys=False, allow_unicode=True, default_flow_style=False), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


@cache
def data(*parts: str) -> dict:
    path = data_root().joinpath(*parts)
    if not path.is_file():
        raise ConfigError(f"data missing: {path} (set SPOTULTRA_DATA_ROOT)")
    found = yaml.safe_load(path.read_text()) or {}
    if not isinstance(found, dict):
        raise ConfigError(f"{path}: expected a mapping")
    return found


def listed(items) -> str:
    return data(*datafiles.MESSAGES_LISTS)["item_separator"].join(items)


def _times() -> dict:
    return data(*datafiles.EXCHANGE_LAYOUT)[TIME_FORMAT]


def stamp(moment: datetime, timespec: str | None = None) -> str:
    times = _times()
    return moment.isoformat(timespec=timespec or times["timespec"]).replace(times["utc_offset"], times["utc_suffix"])


def now() -> str:
    return stamp(datetime.now(timezone.utc), _times()["record_timespec"])


def parse(text: str) -> datetime:
    times = _times()
    return datetime.fromisoformat(text.replace(times["utc_suffix"], times["utc_offset"]))


def _texts() -> dict:
    return data(*datafiles.MESSAGES_CLI)["config"]


def get(section: str, key: str) -> str:
    scoped = (_scoped.get() or {}).get(section, {})
    if key in scoped:
        value = scoped[key]
        if value in (None, ""):
            raise ConfigError(_texts()["not_configured"].format(section=section, key=key))
        return str(value)
    env = os.environ.get(_env(section, key))
    if env:
        return env
    value = (settings().get(section) or {}).get(key)
    if value in (None, ""):
        raise ConfigError(_texts()["not_configured"].format(section=section, key=key))
    return str(value)


def section(name: str) -> dict:
    return {**(settings().get(name) or {}), **(_scoped.get() or {}).get(name, {})}


@contextmanager
def scope(values: dict):
    if not isinstance(values, dict) or any(not isinstance(name, str) or not isinstance(items, dict) for name, items in values.items()):
        raise ConfigError(_texts()["scope_not_mapping"])
    current = deepcopy(_scoped.get() or {})
    for name, items in values.items():
        current.setdefault(name, {}).update(deepcopy(items))
    token = _scoped.set(current)
    try:
        yield
    finally:
        _scoped.reset(token)
