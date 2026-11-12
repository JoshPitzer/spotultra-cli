from ....errors import SpecError
from ..parsing.terms import COLUMN_KEYS, MEASURE_KEYS, MODEL_KEYS, RELATIONSHIP, TABLE_KEYS
from . import lookup

SCALAR_ORDER = ["name", "culture", "measures_table"]
SCALAR_KEYS = MODEL_KEYS & set(SCALAR_ORDER)


def set_measure(model: dict, args) -> str:
    args = lookup.operands(args, ("name",), MEASURE_KEYS - {"name"})
    name, rest = lookup.valid_name(args, "name"), {k: v for k, v in args.items() if k != "name"}
    found = lookup.measure_of(model, name)
    if found:
        found[0][found[1]].update(rest)
        return f"{found[0][found[1]]['name']}: set {', '.join(rest) or 'nothing'}"
    if not rest.get("expr"):
        raise SpecError(f"no measure '{name}'; a new measure needs expr")
    if not isinstance(model.get("measures"), list):
        model["measures"] = []
    model["measures"].append({"name": name, **rest})
    return f"{name}: added"


def set_column(model: dict, args) -> str:
    args = lookup.operands(args, ("table", "column"), COLUMN_KEYS)
    table, columns, column = lookup.column_of(model, args)
    rest = {k: v for k, v in args.items() if k not in ("table", "column")}
    if not rest:
        raise SpecError("give the keys to set")
    columns[column] = {**lookup.entry_of(columns[column]), **rest}
    return f"{table}[{column}]: set {', '.join(rest)}"


def unset_column(model: dict, args) -> str:
    args = lookup.operands(args, ("table", "column", "keys"), ())
    table, columns, column = lookup.column_of(model, args)
    keys = args["keys"] if isinstance(args["keys"], list) else [args["keys"]]
    unknown = [k for k in keys if k not in COLUMN_KEYS]
    if unknown:
        raise SpecError(f"unknown column keys {unknown}; column keys: {', '.join(sorted(COLUMN_KEYS))}")
    entry = lookup.entry_of(columns[column])
    removed = [k for k in keys if k in entry]
    columns[column] = {k: v for k, v in entry.items() if k not in removed}
    absent = [k for k in keys if k not in removed]
    return f"{table}[{column}]: removed {', '.join(removed) or 'nothing'}" + (f" (not set: {', '.join(absent)})" if absent else "")


def put_column(model: dict, args) -> str:
    args = lookup.operands(args, ("table", "column"), COLUMN_KEYS)
    table, spec = lookup.table_of(model, args["table"])
    column = lookup.valid_name(args, "column")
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


def put_table(model: dict, args) -> str:
    args = lookup.operands(args, ("name",), TABLE_KEYS)
    name, entry = lookup.valid_name(args, "name"), {k: v for k, v in args.items() if k != "name"}
    tables = lookup.tables_of(model)
    found = next((t for t in tables if str(t).casefold() == name.casefold()), None)
    if found is None:
        lookup.require_free(lookup.names_of(model), name, None, "table")
        tables[name] = entry
        return f"{name}: added"
    model["tables"] = {name if k == found else k: entry if k == found else v for k, v in tables.items()}
    return f"{name}: replaced"


def remove(model: dict, args) -> str:
    args = lookup.operands(args, (), ("table", "column", "measure"))
    given = set(args)
    if given == {"measure"}:
        found = lookup.measure_of(model, str(args["measure"]))
        if found is None:
            raise SpecError(f"no measure '{args['measure']}'")
        return f"measure {found[0].pop(found[1])['name']}: removed"
    if given == {"table"}:
        table = lookup.table_of(model, args["table"])[0]
        del lookup.tables_of(model)[table]
        return f"table {table}: removed" + lookup.counted({"relationships": _unlink(model, lambda t, c: t == table)})
    if given == {"table", "column"}:
        table, columns, column = lookup.column_of(model, args)
        del columns[column]
        return f"column {table}[{column}]: removed" + lookup.counted({"relationships": _unlink(model, lambda t, c: (t, c) == (table, column))})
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


def set_expression(model: dict, args) -> str:
    args = lookup.operands(args, ("name", "m"), ())
    name = lookup.valid_name(args, "name")
    if not isinstance(model.get("expressions"), dict):
        model["expressions"] = {}
    existed = name in model["expressions"]
    model["expressions"][name] = str(args["m"])
    return f"{name}: {'replaced' if existed else 'added'}"


def set_scalar(model: dict, args) -> str:
    args = lookup.operands(args, (), SCALAR_KEYS)
    if not args:
        raise SpecError(f"give one or more of {', '.join(sorted(SCALAR_KEYS))}")
    bad = [k for k, v in args.items() if isinstance(v, (dict, list)) or v in (None, "")]
    if bad:
        raise SpecError(f"{', '.join(bad)} must be a single value")
    merged = {**model, **{k: str(v) for k, v in args.items()}}
    model.clear()
    model.update({k: merged[k] for k in sorted(merged, key=lambda k: SCALAR_ORDER.index(k) if k in SCALAR_ORDER else len(SCALAR_ORDER))})
    return ", ".join(f"{k} = {v}" for k, v in args.items())
