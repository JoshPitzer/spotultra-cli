from functools import cache
from pathlib import Path

import yaml

from . import config
from .errors import ConfigError

HELP_DIR = "help"
ROOT_FILE = "spotultra.yaml"
COMMANDS_DIR = "commands"


def _read(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"help text missing: {path} (set SPOTULTRA_DATA_ROOT)")
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    return data


@cache
def root() -> dict:
    return _read(config.data_root() / HELP_DIR / ROOT_FILE)


@cache
def command(name: str) -> dict:
    return _read(config.data_root() / HELP_DIR / COMMANDS_DIR / f"{name}.yaml")


def commands() -> list[str]:
    folder = config.data_root() / HELP_DIR / COMMANDS_DIR
    return sorted(p.stem for p in folder.glob("*.yaml")) if folder.is_dir() else []


def option(name: str) -> str:
    text = (root().get("options") or {}).get(name)
    if not text:
        raise ConfigError(f"{HELP_DIR}/{ROOT_FILE}: no help for option {name}")
    return str(text)


def argument(name: str, flag: str) -> str:
    text = (command(name).get("arguments") or {}).get(flag)
    if not text:
        raise ConfigError(f"{HELP_DIR}/{COMMANDS_DIR}/{name}.yaml: no help for argument {flag}")
    return str(text)


def group(name: str) -> str | None:
    value = command(name).get("group")
    return str(value) if value else None
