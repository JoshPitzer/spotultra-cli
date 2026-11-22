import hashlib
import json
import re
import textwrap
from pathlib import Path

from ... import config
from .. import storage
from . import policy
from .semantic import Column, Measure, Model, Table

FORMAT_PATH = ("formats", "tmdl.yaml")


def name(n: str) -> str:
    return n if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) else "'" + n.replace("'", "''") + "'"


def write(model: Model, out_dir: Path) -> Path:
    words = _words()
    target = storage.child_path(out_dir, model.name, ".SemanticModel")
    with storage.staged_directory(target) as root:
        tables_dir = root / "definition" / "tables"
        tables_dir.mkdir(parents=True)
        (root / "definition.pbism").write_text(json.dumps({"version": "4.0", "settings": {}}) + "\n")
        (root / "definition" / "database.tmdl").write_text(words["database"].format(level=_level(model, words)))
        (root / "definition" / "model.tmdl").write_text(_model(model))
        if model.expressions:
            (root / "definition" / "expressions.tmdl").write_text(_expressions(model.expressions))
        if model.relationships:
            (root / "definition" / "relationships.tmdl").write_text(_relationships(model))
        for t, file_name in zip(model.tables, file_names([t.name for t in model.tables]), strict=True):
            (tables_dir / f"{file_name}.tmdl").write_text(_table(t))
    return target


def file_names(names: list[str]) -> list[str]:
    plain = [re.sub(r"[^A-Za-z0-9_ -]", "_", n).strip(" ")[:100] or "_" for n in names]
    folded = [p.casefold() for p in plain]
    return [p if p == n and folded.count(p.casefold()) == 1 else f"{p}-{hashlib.sha256(n.encode()).hexdigest()[:8]}" for p, n in zip(plain, names, strict=True)]


def _model(model: Model) -> str:
    head = [
        "model Model",
        f"\tculture: {model.culture}",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        f"\tsourceQueryCulture: {model.culture}",
        "\tdiscourageImplicitMeasures",
        "",
    ]
    return "\n".join([*head, *(f"ref table {name(t.name)}" for t in model.tables)]) + "\n"


def _expressions(expressions: dict[str, str]) -> str:
    lines = []
    for n, e in expressions.items():
        lines += [*_assign(f"expression {name(n)}", e, 0), f"\tlineageTag: {n}", ""]
    return "\n".join(lines)


def _relationships(model: Model) -> str:
    lines = []
    for i, r in enumerate(model.relationships):
        lines.append(f"relationship r{i:03d}")
        if not r.active:
            lines.append("\tisActive: false")
        if r.both_directions:
            lines.append("\tcrossFilteringBehavior: bothDirections")
        lines += [f"\tfromColumn: {name(r.from_table)}.{name(r.from_column)}", f"\ttoColumn: {name(r.to_table)}.{name(r.to_column)}", ""]
    return "\n".join(lines)


def _words() -> dict:
    return config.data(*FORMAT_PATH)


def _table(t: Table) -> str:
    words = _words()
    lines = _doc(t.desc, 0) + [f"table {name(t.name)}"] + (["\tisHidden"] if t.hidden else []) + [""]
    for m in t.measures:
        lines += _measure(m)
    for c in t.columns:
        lines += _column(c, words)
    lines += [*_partition(t, words), "", *_policy(t)]
    return "\n".join(lines) + "\n"


def _policy(t: Table) -> list[str]:
    if not t.policy:
        return []
    lines = ["\t" + policy.keyword(), *_props(policy.properties(t.policy), 2)]
    for key, expression in policy.assigned(t).items():
        lines += _assign(key, expression, 2)
    return [*lines, ""]


def _kind(t: Table, words: dict) -> dict:
    return words["kinds"]["entity" if t.entity else "m"]


def _mode(t: Table, words: dict) -> str:
    return t.mode or words["modes"][_kind(t, words)["mode"]]


def _partition(t: Table, words: dict) -> list[str]:
    kind = _kind(t, words)
    head = ["\t" + words["partition"].format(name=name(t.name), kind=kind["keyword"]), *_props({words["mode"]: _mode(t, words)}, 2), "\t" * 2 + kind["source"]]
    if not t.entity:
        return [*head, _indent(t.m, 4)]
    source = words["entity_source"]
    return head + _props({source["entity"]: t.entity, source["schema"]: t.schema, source["expression"]: t.expression}, 3)


def _level(model: Model, words: dict) -> int:
    direct_lake = words["modes"]["direct_lake"]
    used = {"base": True, "direct_lake_table": any(_mode(t, words) == direct_lake for t in model.tables), **policy.features(model)}
    return max(words["compatibility_levels"][feature] for feature, on in used.items() if on)


def _measure(m: Measure) -> list[str]:
    props = {"formatString": m.format, "displayFolder": m.folder, "isHidden": m.hidden}
    return _doc(m.desc, 1) + _assign(f"measure {name(m.name)}", m.expr, 1) + _props(props, 2) + [""]


def _column(c: Column, words: dict) -> list[str]:
    head = f"column {name(c.name)}"
    lines = _doc(c.desc, 1) + (_assign(head, c.expr, 1) if c.expr else ["\t" + head])
    props = {
        "dataType": c.type,
        "formatString": c.format,
        "isHidden": c.hidden,
        "displayFolder": c.folder,
        "dataCategory": c.category,
        "summarizeBy": c.summarize,
        "sortByColumn": name(c.sort_by) if c.sort_by else None,
        words["source_column"]: None if c.expr else (c.source or c.name),
    }
    return lines + _props(props, 2) + [""]


def _assign(head: str, expr: str, depth: int) -> list[str]:
    body = textwrap.dedent(str(expr)).strip("\n")
    if "\n" in body:
        return ["\t" * depth + f"{head} =", _indent(body, depth + 2)]
    return ["\t" * depth + f"{head} = {body.strip()}"]


def _props(props: dict, depth: int) -> list[str]:
    return ["\t" * depth + (k if v is True else f"{k}: {v}") for k, v in props.items() if v not in (None, False, "")]


def _doc(text: str | None, depth: int) -> list[str]:
    return ["\t" * depth + "/// " + " ".join(str(text).split())] if text else []


def _indent(text: str, depth: int) -> str:
    return textwrap.indent(textwrap.dedent(text).strip("\n"), "\t" * depth)
