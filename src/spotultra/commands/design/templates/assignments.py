from pathlib import Path

import yaml

from ....errors import ProjectError


def parse(values: list[str], file: str | None) -> dict:
    if bool(values) == bool(file):
        raise ProjectError("report-template set takes `--value <file>.<path>=<value>` (repeatable) or `-f <values.yaml>`, not both and not neither")
    if file:
        path = Path(file)
        if not path.is_file():
            raise ProjectError(f"{path} not found")
        try:
            data = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ProjectError(f"{path}: not readable as YAML: {e}") from None
        if not isinstance(data, dict) or not data:
            raise ProjectError(f"{path}: expected a mapping of template files to the values to set, such as theme: {{colors: {{accent: '#1B8CF5'}}}}")
        return data
    out: dict = {}
    for item in values:
        key, sep, raw = item.partition("=")
        parts = [p for p in key.strip().split(".")]
        if not sep or len(parts) < 2 or any(not p for p in parts):
            raise ProjectError(f"{item!r}: a value is written <file>.<path>=<value>, such as theme.colors.accent=#1B8CF5")
        node = out
        for depth, part in enumerate(parts[:-1]):
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ProjectError(f"{item!r}: {'.'.join(parts[: depth + 1])} is already set to a value by an earlier --value")
        if parts[-1] in node:
            raise ProjectError(f"{item!r}: {key.strip()} is already set by an earlier --value; give each path once")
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
