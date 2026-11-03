from pathlib import Path

import yaml

from ..errors import SpecError


class Mapping(dict):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mark: tuple[int, int] | None = None
        self.marks: dict[str, tuple[int, int]] = {}
        self.raw: dict[str, str] = {}
        self.quoted: set[str] = set()
        self.complex: set[str] = set()
        self.flow = False


class Sequence(list):
    def __init__(self, *args):
        super().__init__(*args)
        self.mark: tuple[int, int] | None = None
        self.marks: list[tuple[int, int]] = []


def _position(mark) -> tuple[int, int]:
    return mark.line + 1, mark.column + 1


class _Builder:
    def __init__(self, path: str, constructor: yaml.constructor.SafeConstructor):
        self.path, self.constructor, self.errors = path, constructor, []

    def build(self, node):
        if isinstance(node, yaml.MappingNode):
            self.constructor.flatten_mapping(node)
            out = Mapping()
            out.mark, out.flow = _position(node.start_mark), bool(node.flow_style)
            for key_node, value_node in node.value:
                key = str(key_node.value) if isinstance(key_node, yaml.ScalarNode) else str(self.build(key_node))
                if not isinstance(key_node, yaml.ScalarNode):
                    out.complex.add(key)
                if key in out:
                    line, column = _position(key_node.start_mark)
                    self.errors.append(f"{self.path}:{line}:{column}: duplicate key '{key}'")
                out[key] = self.build(value_node)
                out.marks[key] = _position(key_node.start_mark)
                if isinstance(value_node, yaml.ScalarNode):
                    out.raw[key] = str(value_node.value)
                    if value_node.style in ("'", '"'):
                        out.quoted.add(key)
            return out
        if isinstance(node, yaml.SequenceNode):
            out = Sequence(self.build(n) for n in node.value)
            out.mark, out.marks = _position(node.start_mark), [_position(n.start_mark) for n in node.value]
            return out
        return self.constructor.construct_object(node, deep=True)


def load(path: Path, text: str | None = None):
    path = Path(path)
    source = path.read_text() if text is None else text
    try:
        loader = yaml.SafeLoader(source)
        try:
            node = loader.get_single_node()
            builder = _Builder(path.name, loader)
            data = builder.build(node) if node is not None else None
        finally:
            loader.dispose()
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f"{path.name}:{mark.line + 1}:{mark.column + 1}" if mark else path.name
        problem = str(e.problem or e.context)
        hint = ""
        if "expected ',' or ']'" in problem:
            hint = "; a flow list [...] cannot hold Table[Column] items unquoted: write the field list as one comma-separated string, or quote each item"
        raise SpecError(f"{where}: invalid YAML: {problem}{hint}") from None
    if builder.errors:
        raise SpecError("\n".join(builder.errors))
    return data


def where(path: Path | str | None, container, key=None) -> str:
    name = Path(path).name if path else ""
    position = None
    if isinstance(container, Mapping):
        position = container.marks.get(key) if key is not None else container.mark
    elif isinstance(container, Sequence) and isinstance(key, int) and key < len(container.marks):
        position = container.marks[key]
    elif isinstance(container, Sequence):
        position = container.mark
    if position:
        return f"{name}:{position[0]}:{position[1]}" if name else f"line {position[0]}:{position[1]}"
    return name


def raw(container, key) -> str | None:
    if isinstance(container, Mapping) and key in container.raw:
        return container.raw[key]
    value = container.get(key) if isinstance(container, dict) else None
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def unknown_keys(container: dict, allowed: set[str]) -> list[str]:
    found = []
    keys = list(container)
    for i, key in enumerate(keys):
        if key in allowed:
            continue
        hint = ""
        if isinstance(container, Mapping) and container.flow and container[key] is None and i:
            hint = f"; if '{key}' is part of the '{keys[i - 1]}' value, quote that value (a comma inside {{...}} starts a new key)"
        found.append((key, hint))
    return [f"unknown keys {sorted(k for k, _ in found)}" + "".join(h for _, h in found)] if found else []


class Errors:
    def __init__(self, path: Path | str | None = None):
        self.path = path
        self.messages: list[str] = []

    def add(self, container, key, message: str) -> None:
        location = where(self.path, container, key)
        self.messages.append(f"{location}: {message}" if location else message)

    def extend(self, messages: list[str]) -> None:
        self.messages += messages

    def check(self) -> None:
        if self.messages:
            raise SpecError("\n".join(dict.fromkeys(self.messages)))


def quoted(container, key) -> bool:
    return isinstance(container, Mapping) and key in container.quoted
