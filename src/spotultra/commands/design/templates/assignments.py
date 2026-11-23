from pathlib import Path

import yaml

from .... import config
from ....errors import ProjectError
from ....exchange import layout

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
COMMON_FILE = "common.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["assignments"]


def parse(values: list[str], file: str | None) -> dict:
    if bool(values) == bool(file):
        raise ProjectError(_messages()["values_or_file"])
    if file:
        path = Path(file)
        if not path.is_file():
            raise ProjectError(config.data(MESSAGES_DIR, COMMON_FILE)["files"]["not_found"].format(path=path))
        try:
            data = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ProjectError(_messages()["not_yaml"].format(path=path, error=e)) from None
        if not isinstance(data, dict) or not data:
            raise ProjectError(_messages()["not_mapping"].format(path=path))
        return data
    syntax = layout.names()["template_values"]
    out: dict = {}
    for item in values:
        key, sep, raw = item.partition(syntax["separator"])
        parts = [p for p in key.strip().split(syntax["path_separator"])]
        if not sep or len(parts) < 2 or any(not p for p in parts):
            raise ProjectError(_messages()["value_form"].format(item=item))
        node = out
        for depth, part in enumerate(parts[:-1]):
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ProjectError(_messages()["under_value"].format(item=item, path=syntax["path_separator"].join(parts[: depth + 1])))
        if parts[-1] in node:
            raise ProjectError(_messages()["given_twice"].format(item=item, key=key.strip()))
        node[parts[-1]] = scalar(raw.strip())
    return out


def scalar(raw: str):
    if raw == "":
        return ""
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw
    if value is None and raw not in ("null", "~"):
        return raw
    if isinstance(value, dict) and ":" not in raw:
        return raw
    return value
