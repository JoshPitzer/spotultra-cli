import json
import os
import shutil
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import yaml

from . import datafiles, textfiles, yamltext
from .errors import ConfigError, NotConfigured

INSTALL_SECTION = "auth"
INSTALL_HOME = "home"
INSTALL_FILE = "settings"
CONFIG_OVERRIDE = "SPOTULTRA_CONFIG"
CORPUS_OVERRIDE = "SPOTULTRA_CORPUS_ROOT"
MCP_SECTION = "mcp"
TIME_FORMAT = "time_format"
_scoped: ContextVar[dict | None] = ContextVar("spotultra_settings", default=None)


def workspace_override() -> str | None:
    return os.environ.get("SPOTULTRA_WORKSPACE")


def data_root() -> Path:
    configured = os.environ.get("SPOTULTRA_DATA_ROOT")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parent / datafiles.PACKAGE_DATA_DIR


def corpus_root() -> Path:
    configured = os.environ.get(CORPUS_OVERRIDE)
    if configured:
        return Path(configured).expanduser()
    mcp = section(MCP_SECTION)
    folder = os.environ.get(_env(MCP_SECTION, "data_root")) or mcp.get("data_root") or _recorded_data_root(mcp["location"])
    return Path(str(folder)).expanduser() / str(mcp["corpus"])


def _recorded_data_root(location: dict) -> str:
    home = os.environ.get(location["environment"]) or location["homes"].get(sys.platform)
    try:
        return str(json.loads(textfiles.read(Path(home).expanduser() / location["file"]))[location["key"]])
    except (OSError, ValueError, KeyError, TypeError):
        raise ConfigError(_texts()["corpus_unknown"].format(environment=location["environment"])) from None


def resource(*parts: str) -> Path:
    if not datafiles.corpus_owned(parts):
        return data_root().joinpath(*parts)
    path = corpus_root().joinpath(datafiles.CORPUS_FILES_DIR, *parts)
    if not path.exists():
        raise ConfigError(_texts()["corpus_missing"].format(path=path))
    return path


def settings() -> dict:
    path = installed(_shipped())
    return _settings(str(path), path.stat().st_mtime_ns if path.is_file() else None, os.environ.get(CONFIG_OVERRIDE))


def clear() -> None:
    _shipped.cache_clear()
    _settings.cache_clear()


@cache
def _shipped() -> dict:
    shipped = data_root().joinpath(*datafiles.CONFIG_SETTINGS)
    if not shipped.exists():
        raise ConfigError(f"settings not found: {shipped} (set SPOTULTRA_DATA_ROOT)")
    return yamltext.read(shipped) or {}


@cache
def _settings(path: str, stamp: int | None, override: str | None) -> dict:
    merged = deepcopy(_shipped())
    for layer in (_installed_sections(Path(path)), _override_sections(override)):
        for section, values in layer.items():
            merged.setdefault(section, {}).update(values or {})
    return merged


def installed(merged: dict | None = None) -> Path:
    home = (merged or _shipped()).get(INSTALL_SECTION) or {}
    folder = os.environ.get(_env(INSTALL_SECTION, INSTALL_HOME)) or home.get(INSTALL_HOME)
    return Path(str(folder)).expanduser() / str(home.get(INSTALL_FILE))


def _text(path: Path) -> str:
    try:
        return textfiles.read(path)
    except (OSError, ValueError) as error:
        raise ConfigError(_texts()["unreadable"].format(path=path, error=error)) from None


def _parsed(path: Path, text: str) -> dict:
    try:
        held = yamltext.load(text)
    except yaml.YAMLError as error:
        raise ConfigError(_texts()["unreadable"].format(path=path, error=error)) from None
    held = {} if held is None else held
    if not isinstance(held, dict) or any(values is not None and not isinstance(values, dict) for values in held.values()):
        raise ConfigError(_texts()["not_mapping"].format(path=path))
    return held


def _sections(path: Path) -> dict:
    return _parsed(path, _text(path))


def _installed_sections(path: Path) -> dict:
    return _sections(path) if path.is_file() else {}


def _override_sections(override: str | None) -> dict:
    if not override:
        return {}
    try:
        return _sections(Path(override).expanduser())
    except ConfigError as error:
        raise ConfigError(_texts()["override_unusable"].format(name=CONFIG_OVERRIDE, problem=error)) from None


def _env(section: str, key: str) -> str:
    return f"SPOTULTRA_{section}_{key}".upper()


def overriding(section: str, key: str) -> tuple[str, str] | None:
    name = _env(section, key)
    if os.environ.get(name):
        return name, os.environ[name]
    override = os.environ.get(CONFIG_OVERRIDE)
    value = (_override_sections(override).get(section) or {}).get(key)
    return (str(Path(override).expanduser()), str(value)) if value not in (None, "") else None


def _link_target(path: Path) -> Path:
    if not path.is_symlink():
        return path
    target = path.resolve()
    if not target.is_file():
        raise ConfigError(_texts()["link_target_missing"].format(path=path, target=target))
    return target


def _replace(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        textfiles.write(temporary, text)
        if path.is_file():
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def record(section: str, key: str, value: str) -> Path:
    path = installed()
    target = _link_target(path)
    text = _text(target) if target.is_file() else ""
    _parsed(target, text)
    _replace(target, yamltext.with_value(text, section, key, value))
    _settings.cache_clear()
    return path


@cache
def data(*parts: str) -> dict:
    path = resource(*parts)
    if not path.is_file():
        raise ConfigError(f"data missing: {path} (set SPOTULTRA_DATA_ROOT)")
    found = yamltext.read(path) or {}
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
    return stamp(datetime.now(UTC), _times()["record_timespec"])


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
            raise NotConfigured(_texts()["not_configured"].format(section=section, key=key))
        return str(value)
    env = os.environ.get(_env(section, key))
    if env:
        return env
    value = (settings().get(section) or {}).get(key)
    if value in (None, ""):
        raise NotConfigured(_texts()["not_configured"].format(section=section, key=key))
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
