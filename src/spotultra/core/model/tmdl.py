import hashlib
import json
import re
import textwrap
from dataclasses import replace
from pathlib import Path

from ... import config
from .. import dax, storage
from . import policy
from .semantic import Column, Measure, Model, Table

FORMAT_PATH = ("formats", "tmdl.yaml")
KINDS_PATH = ("exchange", "kinds.yaml")
ITEM_KIND = "semantic_model"


def name(n: str) -> str:
    shape = _words()["identifier"]
    return n if re.fullmatch(shape["plain"], n) else shape["quote"] + n.replace(shape["quote"], shape["quote_escaped"]) + shape["quote"]


def write(model: Model, out_dir: Path) -> Path:
    words = _words()
    files = words["files"]
    target = storage.child_path(out_dir, model.name, "." + config.data(*KINDS_PATH)[ITEM_KIND])
    with storage.staged_directory(target) as root:
        definition = root / files["definition"]
        tables_dir = definition / files["tables"]
        tables_dir.mkdir(parents=True)
        (root / files["pbism"]).write_text(json.dumps(words["pbism"]) + "\n")
        (definition / files["database"]).write_text(words["database"].format(level=_level(model, words)))
        (definition / files["model"]).write_text(_model(model))
        if model.expressions:
            (definition / files["expressions"]).write_text(_expressions(model.expressions))
        if model.relationships:
            (definition / files["relationships"]).write_text(_relationships(model))
        for t, file_name in zip(model.tables, file_names([t.name for t in model.tables]), strict=True):
            (tables_dir / words["table_file"].format(name=file_name)).write_text(_table(_qualified(t, model)))
    return target


def file_names(names: list[str]) -> list[str]:
    shape = _words()["file_names"]
    plain = [re.sub(shape["unsafe"], shape["replacement"], n).strip(shape["trimmed"])[: shape["length"]] or shape["empty"] for n in names]
    folded = [p.casefold() for p in plain]
    return [
        p if p == n and folded.count(p.casefold()) == 1 else shape["hashed"].format(name=p, digest=hashlib.sha256(n.encode()).hexdigest()[: shape["digest"]])
        for p, n in zip(plain, names, strict=True)
    ]


def _model(model: Model) -> str:
    words = _words()
    head = [line.format(culture=model.culture) for line in words["model_head"]]
    return words["line"].join([*head, *(words["objects"]["table_reference"].format(name=name(t.name)) for t in model.tables)]) + words["line"]


def _expressions(expressions: dict[str, str]) -> str:
    words = _words()
    lines = []
    for n, e in expressions.items():
        lines += [*_assign(words["objects"]["expression"].format(name=name(n)), e, 0), words["lineage_tag"].format(name=n), ""]
    return words["line"].join(lines)


def _relationships(model: Model) -> str:
    words = _words()
    shape = words["relationship_lines"]
    lines = []
    for i, r in enumerate(model.relationships):
        lines.append(words["objects"]["relationship"].format(index=i))
        if not r.active:
            lines.append(shape["inactive"])
        if r.both_directions:
            lines.append(shape["both_directions"])
        lines += [
            shape["from"].format(table=name(r.from_table), column=name(r.from_column)),
            shape["to"].format(table=name(r.to_table), column=name(r.to_column)),
            "",
        ]
    return words["line"].join(lines)


def _words() -> dict:
    return config.data(*FORMAT_PATH)


def _table(t: Table) -> str:
    words = _words()
    hidden = [words["indent"] + words["properties"]["hidden"]] if t.hidden else []
    lines = [*_doc(t.desc, 0), words["objects"]["table"].format(name=name(t.name)), *hidden, ""]
    for m in t.measures:
        lines += _measure(m)
    lines += [*_columns(t, words), *_partition(t, words), "", *_policy(t)]
    return words["line"].join(lines) + words["line"]


def _calculated(t: Table) -> bool:
    return t.dax is not None or t.fields is not None


def _columns(t: Table, words: dict) -> list[str]:
    if t.fields is not None:
        return _parameter_columns(t, words)
    return [line for c in t.columns for line in _column(c, words, _calculated(t))]


def _parameter_columns(t: Table, words: dict) -> list[str]:
    shape = words["field_parameter"]
    refs = {role: name(c.name) for role, c in zip(shape["columns"], t.columns, strict=True)}
    lines = []
    for role, column in shape["columns"].items():
        lines += [words["indent"] + words["column"].format(name=refs[role]), *_props(_filled(column["properties"], refs), 2)]
        for block, props in (column.get("blocks") or {}).items():
            lines += ["", words["indent"] * 2 + block, *_props(_filled(props, refs), 3)]
        for key, value in (column.get("extended") or {}).items():
            lines += ["", *_assign(shape["extended_property"].format(name=key), json.dumps(value, indent=shape["json_indent"]), 2)]
        lines.append("")
    return lines


def _filled(props: dict, refs: dict) -> dict:
    return {k: v if v is True else str(v).format(**refs) for k, v in props.items()}


def _calculation(t: Table, words: dict) -> str:
    if t.fields is None:
        return t.dax
    shape = words["field_parameter"]
    rows = [shape["row"].format(label=dax.string(label), field=field, position=position) for position, (field, label) in enumerate(t.fields)]
    return shape["source"].format(rows=shape["separator"].join(rows))


def _qualified(t: Table, model: Model) -> Table:
    if t.fields is None:
        return t
    return replace(t, fields=[_reference(field, label, model) for field, label in t.fields])


def _reference(field: str, label: str | None, model: Model) -> tuple[str, str]:
    found = dax.references(field, [t.name for t in model.tables])
    owners = {measure.casefold(): table for measure, table in model.measures().items()}
    pairs = found["qualified"] or [(owners.get(n.casefold()), n) for n in found["bare"]]
    owner, own = next(iter(pairs), (None, field))
    return (dax.column(owner, own) if owner else field), label or own


def _policy(t: Table) -> list[str]:
    if not t.policy:
        return []
    lines = [_words()["indent"] + policy.keyword(), *_props(policy.properties(t.policy), 2)]
    for key, expression in policy.assigned(t).items():
        lines += _assign(key, expression, 2)
    return [*lines, ""]


def _kind(t: Table, words: dict) -> dict:
    return words["kinds"]["entity" if t.entity else "calculated" if _calculated(t) else "m"]


def _mode(t: Table, words: dict) -> str:
    return t.mode or words["modes"][_kind(t, words)["mode"]]


def _partition(t: Table, words: dict) -> list[str]:
    kind = _kind(t, words)
    head = [words["indent"] + words["partition"].format(name=name(t.name), kind=kind["keyword"]), *_props({words["mode"]: _mode(t, words)}, 2)]
    if _calculated(t):
        return head + _assign(kind["source"], _calculation(t, words), 2)
    head.append(words["indent"] * 2 + kind["source"])
    if not t.entity:
        return [*head, _indent(t.m, 2 + words["expression_depth"])]
    source = words["entity_source"]
    return head + _props({source["entity"]: t.entity, source["schema"]: t.schema, source["expression"]: t.expression}, 3)


def _level(model: Model, words: dict) -> int:
    direct_lake = words["modes"]["direct_lake"]
    used = {"base": True, "direct_lake_table": any(_mode(t, words) == direct_lake for t in model.tables), **policy.features(model)}
    return max(words["compatibility_levels"][feature] for feature, on in used.items() if on)


def _measure(m: Measure) -> list[str]:
    words = _words()
    named = words["properties"]
    props = {named["format"]: m.format, named["folder"]: m.folder, named["hidden"]: m.hidden}
    return _doc(m.desc, 1) + _assign(words["objects"]["measure"].format(name=name(m.name)), m.expr, 1) + _props(props, 2) + [""]


def _column(c: Column, words: dict, calculated: bool) -> list[str]:
    head = words["column"].format(name=name(c.name))
    lines = _doc(c.desc, 1) + (_assign(head, c.expr, 1) if c.expr else [words["indent"] + head])
    shape, named = words["calculated_column"], words["properties"]
    props = {
        named["data_type"]: c.type,
        named["format"]: c.format,
        named["hidden"]: c.hidden,
        named["folder"]: c.folder,
        named["category"]: c.category,
        named["summarize"]: c.summarize,
        named["sort_by"]: name(c.sort_by) if c.sort_by else None,
        words["source_column"]: None if c.expr else (c.source or (_bracketed(c.name, shape) if calculated else c.name)),
    }
    inferred = shape["inferred"] if calculated and not c.expr else []
    return lines + _props({k: v for k, v in props.items() if k not in inferred}, 2) + [""]


def _bracketed(n: str, shape: dict) -> str:
    return shape["source"].format(name=n.replace(shape["close"], shape["close_escaped"]))


def _assign(head: str, expr: str, depth: int) -> list[str]:
    words = _words()
    line, forms = words["line"], words["assignment"]
    body = textwrap.dedent(str(expr)).strip(line)
    if line in body:
        return [words["indent"] * depth + forms["block"].format(head=head), _indent(body, depth + words["expression_depth"])]
    return [words["indent"] * depth + forms["inline"].format(head=head, body=body.strip())]


def _props(props: dict, depth: int) -> list[str]:
    words = _words()
    return [words["indent"] * depth + (k if v is True else words["property"].format(key=k, value=v)) for k, v in props.items() if v not in (None, False, "")]


def _doc(text: str | None, depth: int) -> list[str]:
    words = _words()
    doc = words["doc"]
    return [words["indent"] * depth + doc["prefix"] + doc["separator"].join(str(text).split())] if text else []


def _indent(text: str, depth: int) -> str:
    words = _words()
    return textwrap.indent(textwrap.dedent(text).strip(words["line"]), words["indent"] * depth)
