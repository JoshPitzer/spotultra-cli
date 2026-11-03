import re
from dataclasses import dataclass, field

_HEAD = re.compile(r"(\w+)(.*)")
_NAME = re.compile(r"'((?:[^']|'')*)'|([^\s=]+)")
_FENCE = "```"


@dataclass
class Node:
    kind: str
    name: str = ""
    expr: str | None = None
    props: dict[str, str] = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)
    desc: str = ""

    def all(self, kind: str) -> list["Node"]:
        return [c for c in self.children if c.kind == kind]

    def first(self, kind: str) -> "Node | None":
        return next((c for c in self.children if c.kind == kind), None)

    def flag(self, prop: str) -> bool:
        return self.props.get(prop, "false").lower() == "true"


def parse(text: str) -> list[Node]:
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    nodes, _ = _block(lines, 0, 0)
    return nodes


def unquote(text: str) -> str:
    match = _NAME.match(text.strip())
    if not match:
        return text.strip()
    return match.group(1).replace("''", "'") if match.group(1) is not None else match.group(2)


def column_ref(text: str) -> str:
    match = re.fullmatch(r"\s*('(?:[^']|'')*'|[^.'\s]+)\.(.+?)\s*", text)
    if not match:
        return text.strip()
    return f"{unquote(match.group(1))}[{unquote(match.group(2))}]"


def _depth(line: str) -> int:
    return len(line) - len(line.lstrip("\t"))


def _block(lines: list[str], i: int, depth: int) -> tuple[list[Node], int]:
    nodes, desc = [], []
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        level = _depth(line)
        if level < depth:
            break
        text = line.strip()
        if level > depth:
            i += 1
            continue
        if text.startswith("///"):
            desc.append(text[3:].strip())
            i += 1
            continue
        node, i = _node(lines, i, level, text)
        node.desc = " ".join(desc)
        desc = []
        nodes.append(node)
    return nodes, i


def _node(lines: list[str], i: int, level: int, text: str) -> tuple[Node, int]:
    word, rest = _HEAD.match(text).groups() if _HEAD.match(text) else (text, "")
    if rest.startswith(":"):
        return Node("property", word, rest[1:].strip()), i + 1
    rest = rest.strip()
    name, inline = "", None
    if rest.startswith("="):
        inline = rest[1:].strip()
    elif rest:
        match = _NAME.match(rest)
        name = unquote(rest[: match.end()]) if match else rest
        after = rest[match.end() :].strip() if match else ""
        if after.startswith("="):
            inline = after[1:].strip()
        elif after:
            name = rest
    node = Node(word, name)
    i += 1
    if inline is not None:
        node.expr, i = _expression(lines, i, level, inline)
    children, i = _block(lines, i, level + 1)
    for child in children:
        if child.kind == "property":
            node.props[child.name] = child.expr or ""
        elif not child.name and child.expr is None and not child.children:
            node.props[child.kind] = "true"
        else:
            node.children.append(child)
    return node, i


def _expression(lines: list[str], i: int, level: int, inline: str) -> tuple[str, int]:
    if inline == _FENCE:
        body = []
        while i < len(lines) and lines[i].strip() != _FENCE:
            body.append(lines[i])
            i += 1
        return _dedent(body), i + 1
    body = [inline] if inline else []
    while i < len(lines):
        line = lines[i]
        if line.strip() and _depth(line) < level + 2:
            break
        body.append(line)
        i += 1
    while body and not body[-1].strip():
        body.pop()
    return _dedent(body), i


def _dedent(body: list[str]) -> str:
    indents = [_depth(line) for line in body if line.strip() and line.startswith("\t")]
    cut = min(indents) if indents else 0
    return "\n".join(line[cut:] if line.startswith("\t" * cut) else line for line in body).strip("\n")
