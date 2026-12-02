from pathlib import Path

import yaml

from . import textfiles

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
EDITOR = yaml.SafeLoader


def load(text: str):
    return yaml.load(text, Loader=LOADER)


def read(path: Path):
    return load(textfiles.read(path))


def dump(data) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False, width=float("inf"))


def with_value(text: str, section: str, key: str, value: str) -> str:
    current = load(text) or {}
    wanted = {**current, section: {**(current.get(section) or {}), key: value}}
    edited = _edited(text, section, key, value)
    return edited if edited is not None and load(edited) == wanted else dump(wanted)


def _entry(node, name: str):
    if not isinstance(node, yaml.MappingNode):
        return None
    return next(((k, v) for k, v in node.value if isinstance(k, yaml.ScalarNode) and k.value == name), None)


def _edited(text: str, section: str, key: str, value: str) -> str | None:
    root = yaml.compose(text, Loader=EDITOR)
    found = _entry(root, section)
    if found is None:
        return text + ("" if not text or text.endswith("\n") else "\n") + dump({section: {key: value}})
    held, line = found[1], dump({key: value}).rstrip("\n")
    if not isinstance(held, yaml.MappingNode) or held.flow_style or not held.value:
        return None
    entry = _entry(held, key)
    if entry is not None:
        return text[: entry[0].start_mark.index] + line + text[entry[1].end_mark.index :]
    last = held.value[-1][1]
    if not isinstance(last, yaml.ScalarNode):
        return None
    end = text.find("\n", last.end_mark.index)
    end = len(text) if end < 0 else end
    return text[:end] + "\n" + " " * held.value[0][0].start_mark.column + line + text[end:]
