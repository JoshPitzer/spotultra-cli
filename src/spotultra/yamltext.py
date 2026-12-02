from pathlib import Path

import yaml

from . import textfiles

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load(text: str):
    return yaml.load(text, Loader=LOADER)


def read(path: Path):
    return load(textfiles.read(path))


def dump(data) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False, width=float("inf"))


def with_value(text: str, section: str, key: str, value: str) -> str:
    current = load(text) or {}
    wanted = {**current, section: {**(current.get(section) or {}), key: value}}
    return _checked(_edited(text, section, key, wanted[section]), wanted) or dump(wanted)


def _checked(text: str, wanted: dict) -> str | None:
    try:
        return text if load(text) == wanted else None
    except yaml.YAMLError:
        return None


def _entry(node, name: str):
    if not isinstance(node, yaml.MappingNode):
        return None
    return next(((k, v) for k, v in node.value if isinstance(k, yaml.ScalarNode) and k.value == name), None)


def _end(text: str, node) -> int:
    end = node.end_mark.index
    return end - 1 if text[end - 1 : end] == "\n" else end


def _spliced(text: str, first, last, replacement: str) -> str:
    return text[: first.start_mark.index] + replacement.rstrip("\n") + text[_end(text, last) :]


def _edited(text: str, section: str, key: str, fields: dict) -> str:
    found = _entry(yaml.compose(text, Loader=LOADER), section)
    if found is None:
        return text + ("" if not text or text.endswith("\n") else "\n") + dump({section: fields})
    return _in_section(text, found[1], key, dump({key: fields[key]})) or _spliced(text, *found, dump({section: fields}))


def _in_section(text: str, held, key: str, line: str) -> str | None:
    if not isinstance(held, yaml.MappingNode) or held.flow_style or not held.value:
        return None
    entry = _entry(held, key)
    if entry is not None:
        return _spliced(text, *entry, line)
    last = held.value[-1][1]
    if not isinstance(last, yaml.ScalarNode):
        return None
    end = text.find("\n", _end(text, last))
    end = len(text) if end < 0 else end
    return text[:end] + "\n" + " " * held.value[0][0].start_mark.column + line.rstrip("\n") + text[end:]
