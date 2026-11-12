from ....errors import SpecError


def operands(args, required: tuple[str, ...], optional) -> dict:
    if not isinstance(args, dict):
        raise SpecError(f"give a mapping with {', '.join(required)}")
    missing = [k for k in required if args.get(k) in (None, "")]
    if missing:
        raise SpecError(f"needs {', '.join(missing)}")
    unknown = sorted(set(args) - set(required) - set(optional))
    if unknown:
        raise SpecError(f"unknown keys {unknown}; allowed: {', '.join([*required, *sorted(optional)])}")
    return args


def valid_name(args: dict, key: str) -> str:
    value = args[key]
    if isinstance(value, (dict, list)) or not str(value).strip():
        raise SpecError(f"`{key}` must be a name")
    return str(value).strip()


def find_named(names, given: str, what: str) -> str:
    if given in names:
        return given
    found = [n for n in names if str(n).casefold() == given.casefold()]
    if len(found) == 1:
        return found[0]
    raise SpecError(f"no {what} '{given}'; {what}s: {', '.join(map(str, names)) or 'none'}")


def require_free(names, new: str, old: str | None, what: str) -> None:
    taken = next((n for n in names if n != old and str(n).casefold() == new.casefold()), None)
    if taken is not None:
        raise SpecError(f"a {what} named '{taken}' exists")


def tables_of(model: dict) -> dict:
    return model["tables"]


def table_of(model: dict, given) -> tuple[str, dict]:
    tables = tables_of(model)
    name = find_named(tables, str(given), "table")
    if not isinstance(tables[name], dict):
        raise SpecError(f"table {name} is not a mapping")
    return name, tables[name]


def column_of(model: dict, args: dict) -> tuple[str, dict, str]:
    table, spec = table_of(model, args["table"])
    columns = spec.get("columns")
    if not isinstance(columns, dict):
        raise SpecError(f"table {table} has no columns")
    return table, columns, find_named(columns, str(args["column"]), f"column of {table}")


def entry_of(spec) -> dict:
    if isinstance(spec, dict):
        return dict(spec)
    words = (spec or "string").split() if isinstance(spec, str) or spec is None else [str(spec)]
    return {"type": words[0], **({"hidden": True} if "hidden" in words[1:] else {})}


def measures_of(model: dict) -> list[tuple[list, int]]:
    lists = [model.get("measures")] + [t.get("measures") for t in tables_of(model).values() if isinstance(t, dict)]
    return [(found, i) for found in lists if isinstance(found, list) for i, m in enumerate(found) if isinstance(m, dict) and "name" in m]


def measure_of(model: dict, given: str) -> tuple[list, int] | None:
    found = measures_of(model)
    exact = [f for f in found if str(f[0][f[1]]["name"]) == given]
    loose = [f for f in found if str(f[0][f[1]]["name"]).casefold() == given.casefold()]
    return (exact or loose or [None])[0]


def names_of(model: dict) -> list[str]:
    return [*map(str, tables_of(model)), str(model.get("measures_table", "_Measures"))]


def counted(parts: dict[str, int]) -> str:
    shown = [f"{k}: {n}" for k, n in parts.items() if n]
    return f" ({', '.join(shown)})" if shown else ""
