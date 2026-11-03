import copy

import yaml

from ...errors import SpecError
from .. import dax, specyaml
from . import declare
from .spec import COLUMN_KEYS, MEASURE_KEYS, MODEL_KEYS, RELATIONSHIP, TABLE_KEYS

TEXT_KEYS = {"name", "desc", "folder", "format", "expr", "m", "source", "from", "else", "else_sort", "sort_by", "culture", "category", "summarize", "type"}
TEXT_MAPS = {"labels", "source", "expressions"}
SCALAR_ORDER = ["name", "culture", "measures_table"]
SCALAR_KEYS = MODEL_KEYS & set(SCALAR_ORDER)


def plain(value, text: bool = False):
    if isinstance(value, list):
        return [plain(v) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        if isinstance(v, (dict, list)):
            out[str(k)] = plain(v, k in TEXT_MAPS)
        elif v is not None and not isinstance(v, str) and (text or k in TEXT_KEYS):
            out[str(k)] = specyaml.raw(value, k)
        else:
            out[str(k)] = v
    return out


def apply(model: dict, operations: list[dict]) -> tuple[dict, list[str]]:
    if not isinstance(model, dict) or not isinstance(model.get("tables"), dict):
        raise SpecError("model.yaml: needs `name` and `tables`")
    if not isinstance(operations, list) or not operations:
        raise SpecError("edits: a list of operations, each a mapping {<operation>: <arguments>}")
    out, changes = copy.deepcopy(model), []
    for i, op in enumerate(operations, 1):
        name, args = _operation(i, op)
        try:
            changes.append(f"{i} {name}: {OPERATIONS[name](out, args)}")
        except SpecError as e:
            raise SpecError(f"operation {i} ({name}): {e}") from None
    return out, changes


def _operation(i: int, op) -> tuple[str, object]:
    if not isinstance(op, dict) or len(op) != 1:
        raise SpecError(f"operation {i}: write one mapping {{<operation>: <arguments>}}, got {op!r}")
    name, args = next(iter(op.items()))
    if name not in OPERATIONS:
        raise SpecError(f"operation {i}: unknown operation '{name}'; operations: {', '.join(OPERATIONS)} (`spotultra edit -h` shows their forms)")
    return name, args


def _args(args, required: tuple[str, ...], optional) -> dict:
    if not isinstance(args, dict):
        raise SpecError(f"give a mapping with {', '.join(required)}")
    missing = [k for k in required if args.get(k) in (None, "")]
    if missing:
        raise SpecError(f"needs {', '.join(missing)}")
    unknown = sorted(set(args) - set(required) - set(optional))
    if unknown:
        raise SpecError(f"unknown keys {unknown}; allowed: {', '.join([*required, *sorted(optional)])}")
    return args


def _name(args: dict, key: str) -> str:
    value = args[key]
    if isinstance(value, (dict, list)) or not str(value).strip():
        raise SpecError(f"`{key}` must be a name")
    return str(value).strip()


def _find(names, given: str, what: str) -> str:
    if given in names:
        return given
    found = [n for n in names if str(n).casefold() == given.casefold()]
    if len(found) == 1:
        return found[0]
    raise SpecError(f"no {what} '{given}'; {what}s: {', '.join(map(str, names)) or 'none'}")


def _free(names, new: str, old: str | None, what: str) -> None:
    taken = next((n for n in names if n != old and str(n).casefold() == new.casefold()), None)
    if taken is not None:
        raise SpecError(f"a {what} named '{taken}' exists")


def _tables(model: dict) -> dict:
    return model["tables"]


def _table(model: dict, given) -> tuple[str, dict]:
    tables = _tables(model)
    name = _find(tables, str(given), "table")
    if not isinstance(tables[name], dict):
        raise SpecError(f"table {name} is not a mapping")
    return name, tables[name]


def _column(model: dict, args: dict) -> tuple[str, dict, str]:
    table, spec = _table(model, args["table"])
    columns = spec.get("columns")
    if not isinstance(columns, dict):
        raise SpecError(f"table {table} has no columns")
    return table, columns, _find(columns, str(args["column"]), f"column of {table}")


def _entry(spec) -> dict:
    if isinstance(spec, dict):
        return dict(spec)
    words = (spec or "string").split() if isinstance(spec, str) or spec is None else [str(spec)]
    return {"type": words[0], **({"hidden": True} if "hidden" in words[1:] else {})}


def _measures(model: dict) -> list[tuple[list, int]]:
    lists = [model.get("measures")] + [t.get("measures") for t in _tables(model).values() if isinstance(t, dict)]
    return [(found, i) for found in lists if isinstance(found, list) for i, m in enumerate(found) if isinstance(m, dict) and "name" in m]


def _measure(model: dict, given: str) -> tuple[list, int] | None:
    found = _measures(model)
    exact = [f for f in found if str(f[0][f[1]]["name"]) == given]
    loose = [f for f in found if str(f[0][f[1]]["name"]).casefold() == given.casefold()]
    return (exact or loose or [None])[0]


def _names(model: dict) -> list[str]:
    return [*map(str, _tables(model)), str(model.get("measures_table", "_Measures"))]


def _counted(parts: dict[str, int]) -> str:
    shown = [f"{k}: {n}" for k, n in parts.items() if n]
    return f" ({', '.join(shown)})" if shown else ""


def _following(parts: list[tuple[str, str]], i: int) -> str:
    for kind, text in parts[i + 1 :]:
        if kind != "comment" and not (kind == "other" and text.isspace()):
            return text[0]
    return ""


def _table_token(kind: str, text: str, following: str, declared: set[str]) -> str | None:
    if kind == "quoted":
        return text[1:-1].replace("''", "'")
    if kind == "spaced":
        return text
    if kind != "word" or text.lower() in declared:
        return None
    return text if following == "[" or (following in (")", ",") and text.lower() not in dax.KEYWORDS) else None


def rewrite(expr: str, tables: list[str], on_table, on_column) -> str:
    parts = list(dax.pieces(expr, tables))
    declared = dax.variables(expr)
    out, qualifier = [], None
    for i, (kind, text) in enumerate(parts):
        if kind == "comment" or (kind == "other" and text.isspace()):
            out.append(text)
            continue
        if kind == "bracket":
            new = on_column(qualifier, text[1:-1].replace("]]", "]"))
            out.append(text if new is None else "[" + new.replace("]", "]]") + "]")
            qualifier = None
            continue
        following = _following(parts, i)
        name = _table_token(kind, text, following, declared)
        qualifier = name if name is not None and following == "[" else None
        new = on_table(name, kind == "quoted") if name is not None else None
        out.append(text if new is None else new)
    return "".join(out)


def _dax(model: dict, change) -> int:
    count = 0
    for owner, holder in _expressions(model):
        if isinstance(holder.get("expr"), str):
            new = change(holder["expr"], owner)
            count += new != holder["expr"]
            holder["expr"] = new
    return count


def _expressions(model: dict):
    for m in model.get("measures") or []:
        if isinstance(m, dict):
            yield None, m
    for name, t in _tables(model).items():
        if not isinstance(t, dict):
            continue
        for m in t.get("measures") or []:
            if isinstance(m, dict):
                yield None, m
        for c in (t.get("columns") or {}).values():
            if isinstance(c, dict):
                yield name, c


def _relink(model: dict, change) -> int:
    lines, count = model.get("relationships") or [], 0
    for i, line in enumerate(lines):
        match = RELATIONSHIP.match(line) if isinstance(line, str) else None
        if not match:
            continue
        a, ac, arrow, b, bc, inactive = match.groups()
        ends = (change(a.strip(), ac), change(b.strip(), bc))
        if ends != ((a.strip(), ac), (b.strip(), bc)):
            lines[i] = _line(ends[0], arrow, ends[1], bool(inactive))
            count += 1
    return count


def _line(start: tuple[str, str], arrow: str, end: tuple[str, str], inactive: bool) -> str:
    return f"{start[0]}[{start[1]}] {arrow} {end[0]}[{end[1]}]" + (" inactive" if inactive else "")


def _token(new: str, quoted: bool) -> str:
    return dax.table(new) if quoted or not dax.simple(new) else new


def _rename_table(model: dict, args) -> str:
    args = _args(args, ("from", "to"), ())
    old, new = _table(model, args["from"])[0], _name(args, "to")
    _free(_names(model), new, old, "table")
    names = [*_names(model), new]
    model["tables"] = {new if k == old else k: v for k, v in _tables(model).items()}
    relationships = _relink(model, lambda t, c: (new if t == old else t, c))

    def table_ref(name: str, quoted: bool) -> str | None:
        return _token(new, quoted) if name.casefold() == old.casefold() else None

    expressions = _dax(model, lambda expr, _: rewrite(expr, names, table_ref, lambda q, c: None))
    return f"{old} -> {new}" + _counted({"relationships": relationships, "expressions": expressions})


def _rename_column(model: dict, args) -> str:
    args = _args(args, ("table", "from", "to"), ())
    table, columns, old = _column(model, {"table": args["table"], "column": args["from"]})
    new, spec = _name(args, "to"), _tables(model)[table]
    _free(columns, new, old, f"column of {table}")
    entry, note = _entry(columns[old]), ""
    bound = not entry.get("expr") and "labels" not in entry
    if bound and "source" in spec and "from" not in entry:
        entry, note = {"from": old, **entry}, f"; from: {old} keeps the source column"
    elif bound and isinstance(spec.get("m"), str):
        spec["m"], note = declare.renamed(spec["m"], old, new), "; the table's M renames the column"
    columns[old] = entry
    spec["columns"] = {new if k == old else k: v for k, v in columns.items()}
    keys = ("sort_by",) if "source" in spec else ("sort_by", "from")
    sorts = 0
    for c in spec["columns"].values():
        for key in keys:
            if isinstance(c, dict) and c.get(key) == old and (key == "sort_by" or "labels" in c):
                c[key], sorts = new, sorts + 1
    relationships = _relink(model, lambda t, c: (t, new if t == table and c == old else c))
    measured = {str(m[0][m[1]]["name"]).casefold() for m in _measures(model)}
    names = _names(model)

    def column_ref(owner):
        def change(qualifier: str | None, name: str) -> str | None:
            if name.casefold() != old.casefold():
                return None
            same = qualifier.casefold() == table.casefold() if qualifier is not None else owner == table and old.casefold() not in measured
            return new if same else None

        return change

    expressions = _dax(model, lambda expr, owner: rewrite(expr, names, lambda n, q: None, column_ref(owner)))
    counts = {"relationships": relationships, "expressions": expressions, "column references": sorts}
    return f"{table}[{old}] -> {table}[{new}]" + _counted(counts) + note


def _set_measure(model: dict, args) -> str:
    args = _args(args, ("name",), MEASURE_KEYS - {"name"})
    name, rest = _name(args, "name"), {k: v for k, v in args.items() if k != "name"}
    found = _measure(model, name)
    if found:
        found[0][found[1]].update(rest)
        return f"{found[0][found[1]]['name']}: set {', '.join(rest) or 'nothing'}"
    if not rest.get("expr"):
        raise SpecError(f"no measure '{name}'; a new measure needs expr")
    if not isinstance(model.get("measures"), list):
        model["measures"] = []
    model["measures"].append({"name": name, **rest})
    return f"{name}: added"


def _set_column(model: dict, args) -> str:
    args = _args(args, ("table", "column"), COLUMN_KEYS)
    table, columns, column = _column(model, args)
    rest = {k: v for k, v in args.items() if k not in ("table", "column")}
    if not rest:
        raise SpecError("give the keys to set")
    columns[column] = {**_entry(columns[column]), **rest}
    return f"{table}[{column}]: set {', '.join(rest)}"


def _unset_column(model: dict, args) -> str:
    args = _args(args, ("table", "column", "keys"), ())
    table, columns, column = _column(model, args)
    keys = args["keys"] if isinstance(args["keys"], list) else [args["keys"]]
    unknown = [k for k in keys if k not in COLUMN_KEYS]
    if unknown:
        raise SpecError(f"unknown column keys {unknown}; column keys: {', '.join(sorted(COLUMN_KEYS))}")
    entry = _entry(columns[column])
    removed = [k for k in keys if k in entry]
    columns[column] = {k: v for k, v in entry.items() if k not in removed}
    absent = [k for k in keys if k not in removed]
    return f"{table}[{column}]: removed {', '.join(removed) or 'nothing'}" + (f" (not set: {', '.join(absent)})" if absent else "")


def _put_column(model: dict, args) -> str:
    args = _args(args, ("table", "column"), COLUMN_KEYS)
    table, spec = _table(model, args["table"])
    column = _name(args, "column")
    if not isinstance(spec.get("columns"), dict):
        spec["columns"] = {}
    columns = spec["columns"]
    found = next((c for c in columns if str(c).casefold() == column.casefold()), None)
    entry = {k: v for k, v in args.items() if k not in ("table", "column")}
    if found is None:
        columns[column] = entry
        return f"{table}[{column}]: added"
    spec["columns"] = {column if k == found else k: entry if k == found else v for k, v in columns.items()}
    return f"{table}[{column}]: replaced"


def _put_table(model: dict, args) -> str:
    args = _args(args, ("name",), TABLE_KEYS)
    name, entry = _name(args, "name"), {k: v for k, v in args.items() if k != "name"}
    tables = _tables(model)
    found = next((t for t in tables if str(t).casefold() == name.casefold()), None)
    if found is None:
        _free(_names(model), name, None, "table")
        tables[name] = entry
        return f"{name}: added"
    model["tables"] = {name if k == found else k: entry if k == found else v for k, v in tables.items()}
    return f"{name}: replaced"


def _remove(model: dict, args) -> str:
    args = _args(args, (), ("table", "column", "measure"))
    given = set(args)
    if given == {"measure"}:
        found = _measure(model, str(args["measure"]))
        if found is None:
            raise SpecError(f"no measure '{args['measure']}'")
        return f"measure {found[0].pop(found[1])['name']}: removed"
    if given == {"table"}:
        table = _table(model, args["table"])[0]
        del _tables(model)[table]
        return f"table {table}: removed" + _counted({"relationships": _unlink(model, lambda t, c: t == table)})
    if given == {"table", "column"}:
        table, columns, column = _column(model, args)
        del columns[column]
        return f"column {table}[{column}]: removed" + _counted({"relationships": _unlink(model, lambda t, c: (t, c) == (table, column))})
    raise SpecError("give {table}, {table, column} or {measure}")


def _unlink(model: dict, gone) -> int:
    lines = model.get("relationships") or []
    kept = [line for line in lines if not _touches(line, gone)]
    if "relationships" in model:
        model["relationships"] = kept
    return len(lines) - len(kept)


def _touches(line, gone) -> bool:
    match = RELATIONSHIP.match(line) if isinstance(line, str) else None
    return bool(match) and (gone(match.group(1).strip(), match.group(2)) or gone(match.group(4).strip(), match.group(5)))


def _ends(text) -> tuple[tuple, str, bool]:
    match = RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        raise SpecError(f"'{text}': write 'Many[Column] -> One[Column]', '<->' for both directions, ' inactive' suffix")
    a, ac, arrow, b, bc, inactive = match.groups()
    return (a.strip().casefold(), ac.casefold(), b.strip().casefold(), bc.casefold()), arrow, bool(inactive)


def _related(model: dict, text) -> tuple[list, int | None]:
    key = _ends(text)[0]
    lines = model.get("relationships") or []
    found = [i for i, line in enumerate(lines) if isinstance(line, str) and RELATIONSHIP.match(line) and _ends(line)[0] == key]
    return lines, found[0] if found else None


def _missing(lines: list, text) -> SpecError:
    return SpecError(f"no relationship '{text}'; relationships: {'; '.join(map(str, lines)) or 'none'}")


def _toggle(model: dict, text, inactive: bool) -> str:
    lines, i = _related(model, text)
    if i is None:
        raise _missing(lines, text)
    match = RELATIONSHIP.match(lines[i])
    a, ac, arrow, b, bc, _ = match.groups()
    lines[i] = _line((a.strip(), ac), arrow, (b.strip(), bc), inactive)
    return lines[i]


def _activate(model: dict, args) -> str:
    return _toggle(model, args, False)


def _deactivate(model: dict, args) -> str:
    return _toggle(model, args, True)


def _add_relationship(model: dict, args) -> str:
    _ends(args)
    lines, i = _related(model, args)
    if i is not None:
        raise SpecError(f"'{lines[i]}' exists; use activate or deactivate")
    if not isinstance(model.get("relationships"), list):
        model["relationships"] = []
    model["relationships"].append(args.strip())
    return f"added {args.strip()}"


def _remove_relationship(model: dict, args) -> str:
    _ends(args)
    lines, i = _related(model, args)
    if i is None:
        raise _missing(lines, args)
    return f"removed {lines.pop(i)}"


def _set_expression(model: dict, args) -> str:
    args = _args(args, ("name", "m"), ())
    name = _name(args, "name")
    if not isinstance(model.get("expressions"), dict):
        model["expressions"] = {}
    existed = name in model["expressions"]
    model["expressions"][name] = str(args["m"])
    return f"{name}: {'replaced' if existed else 'added'}"


def _set(model: dict, args) -> str:
    args = _args(args, (), SCALAR_KEYS)
    if not args:
        raise SpecError(f"give one or more of {', '.join(sorted(SCALAR_KEYS))}")
    bad = [k for k, v in args.items() if isinstance(v, (dict, list)) or v in (None, "")]
    if bad:
        raise SpecError(f"{', '.join(bad)} must be a single value")
    merged = {**model, **{k: str(v) for k, v in args.items()}}
    model.clear()
    model.update({k: merged[k] for k in sorted(merged, key=lambda k: SCALAR_ORDER.index(k) if k in SCALAR_ORDER else len(SCALAR_ORDER))})
    return ", ".join(f"{k} = {v}" for k, v in args.items())


OPERATIONS = {
    "rename_table": _rename_table,
    "rename_column": _rename_column,
    "set_measure": _set_measure,
    "set_column": _set_column,
    "unset_column": _unset_column,
    "put_column": _put_column,
    "put_table": _put_table,
    "remove": _remove,
    "activate": _activate,
    "deactivate": _deactivate,
    "add_relationship": _add_relationship,
    "remove_relationship": _remove_relationship,
    "set_expression": _set_expression,
    "set": _set,
}


FORMS = {
    "rename_table": "{from, to}",
    "rename_column": "{table, from, to}",
    "set_measure": "{name, expr, format, folder, desc, hidden}",
    "set_column": "{table, column, <column keys>}",
    "unset_column": "{table, column, keys: [...]}",
    "put_column": "{table, column, <column entry>}",
    "put_table": "{name, m or source, columns, ...}",
    "remove": "{table} or {table, column} or {measure}",
    "activate": '"A[x] -> B[y]"',
    "deactivate": '"A[x] -> B[y]"',
    "add_relationship": '"A[x] -> B[y] [inactive]"',
    "remove_relationship": '"A[x] -> B[y]"',
    "set_expression": "{name, m}",
    "set": "{name, culture, measures_table}",
}


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


class _Flow(dict):
    pass


def _flow(dumper, value):
    return dumper.represent_mapping("tag:yaml.org,2002:map", value.items(), flow_style=True)


def _text(dumper, value):
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|" if "\n" in value else None)


_Dumper.add_representer(_Flow, _flow)
_Dumper.add_representer(str, _text)


def _lines(value) -> bool:
    if isinstance(value, dict):
        return any(_lines(v) for v in value.values())
    if isinstance(value, list):
        return any(_lines(v) for v in value)
    return isinstance(value, str) and "\n" in value


def _shaped(value):
    return _Flow(value) if isinstance(value, dict) and not _lines(value) else value


def _shaped_table(table):
    if not isinstance(table, dict):
        return table
    out = dict(table)
    if isinstance(out.get("columns"), dict):
        out["columns"] = {c: _shaped(s) for c, s in out["columns"].items()}
    if isinstance(out.get("measures"), list):
        out["measures"] = [_shaped(m) for m in out["measures"]]
    return out


def text(model: dict, head: list[str]) -> str:
    shaped = {**model, "tables": {n: _shaped_table(t) for n, t in model["tables"].items()}}
    if isinstance(model.get("measures"), list):
        shaped["measures"] = [_shaped(m) for m in model["measures"]]
    body = yaml.dump(shaped, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=float("inf"), default_flow_style=False)
    return "\n".join([*head, body])
