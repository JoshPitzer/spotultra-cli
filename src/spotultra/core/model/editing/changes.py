from .... import config, datafiles
from ....errors import SpecError
from ..parsing import terms
from ..parsing.terms import COLUMN_KEYS, MEASURE_KEYS, MODEL_KEYS, RELATIONSHIP, TABLE_KEYS
from . import lookup

SCALAR_ORDER = list(terms.keys()["scalar_order"])
SCALAR_KEYS = MODEL_KEYS & set(SCALAR_ORDER)


def set_measure(model: dict, args) -> str:
    keys, texts = terms.keys(), terms.texts()
    named, held = keys["name"], keys["measures"]
    args = lookup.operands(args, (named,), MEASURE_KEYS - {named})
    name, rest = lookup.valid_name(args, named), {k: v for k, v in args.items() if k != named}
    found = lookup.measure_of(model, name)
    if found:
        found[0][found[1]].update(rest)
        return texts["edit"]["measure_set"].format(name=found[0][found[1]][named], keys=texts["joins"]["list"].join(rest) or texts["edit"]["nothing"])
    if not rest.get(keys["expr"]):
        raise SpecError(texts["edit"]["measure_needs_expr"].format(name=name))
    if not isinstance(model.get(held), list):
        model[held] = []
    model[held].append({named: name, **rest})
    return texts["edit"]["added"].format(name=name)


def set_column(model: dict, args) -> str:
    arguments, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.texts()
    place = (arguments["table"], arguments["column"])
    args = lookup.operands(args, place, COLUMN_KEYS)
    table, columns, column = lookup.column_of(model, args)
    rest = {k: v for k, v in args.items() if k not in place}
    if not rest:
        raise SpecError(texts["edit"]["keys_needed"])
    columns[column] = {**lookup.entry_of(columns[column]), **rest}
    return texts["edit"]["column_set"].format(table=table, column=column, keys=texts["joins"]["list"].join(rest))


def unset_column(model: dict, args) -> str:
    arguments, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.texts()
    joined = texts["joins"]["list"].join
    args = lookup.operands(args, (arguments["table"], arguments["column"], arguments["keys"]), ())
    table, columns, column = lookup.column_of(model, args)
    given = args[arguments["keys"]]
    keys = given if isinstance(given, list) else [given]
    unknown = [k for k in keys if k not in COLUMN_KEYS]
    if unknown:
        raise SpecError(texts["edit"]["unknown_column_keys"].format(unknown=unknown, keys=joined(sorted(COLUMN_KEYS))))
    entry = lookup.entry_of(columns[column])
    removed = [k for k in keys if k in entry]
    columns[column] = {k: v for k, v in entry.items() if k not in removed}
    absent = [k for k in keys if k not in removed]
    shown = texts["edit"]["column_keys_removed"].format(table=table, column=column, keys=joined(removed) or texts["edit"]["nothing"])
    return shown + (texts["edit"]["not_set"].format(keys=joined(absent)) if absent else "")


def put_column(model: dict, args) -> str:
    arguments, held, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.keys()["columns"], terms.texts()["edit"]
    place = (arguments["table"], arguments["column"])
    args = lookup.operands(args, place, COLUMN_KEYS)
    table, spec = lookup.table_of(model, args[arguments["table"]])
    column = lookup.valid_name(args, arguments["column"])
    if not isinstance(spec.get(held), dict):
        spec[held] = {}
    columns = spec[held]
    found = next((c for c in columns if str(c).casefold() == column.casefold()), None)
    entry = {k: v for k, v in args.items() if k not in place}
    if found is None:
        columns[column] = entry
        return texts["column_added"].format(table=table, column=column)
    spec[held] = {column if k == found else k: entry if k == found else v for k, v in columns.items()}
    return texts["column_replaced"].format(table=table, column=column)


def put_table(model: dict, args) -> str:
    named, texts = config.data(*datafiles.MODEL_EDIT)["arguments"]["name"], terms.texts()["edit"]
    args = lookup.operands(args, (named,), TABLE_KEYS)
    name, entry = lookup.valid_name(args, named), {k: v for k, v in args.items() if k != named}
    tables = lookup.tables_of(model)
    found = next((t for t in tables if str(t).casefold() == name.casefold()), None)
    if found is None:
        lookup.require_free(lookup.names_of(model), name, None, texts["what"]["table"])
        tables[name] = entry
        return texts["added"].format(name=name)
    model[terms.keys()["tables"]] = {name if k == found else k: entry if k == found else v for k, v in tables.items()}
    return texts["replaced"].format(name=name)


def remove(model: dict, args) -> str:
    arguments, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.texts()["edit"]
    table_key, column_key, measure_key = arguments["table"], arguments["column"], arguments["measure"]
    args = lookup.operands(args, (), (table_key, column_key, measure_key))
    given, counts = set(args), texts["counts"]
    if given == {measure_key}:
        found = lookup.measure_of(model, str(args[measure_key]))
        if found is None:
            raise SpecError(texts["no_measure"].format(name=args[measure_key]))
        return texts["measure_removed"].format(name=found[0].pop(found[1])[terms.keys()["name"]])
    if given == {table_key}:
        table = lookup.table_of(model, args[table_key])[0]
        del lookup.tables_of(model)[table]
        return texts["table_removed"].format(table=table) + lookup.counted({counts["relationships"]: _unlink(model, lambda t, c: t == table)})
    if given == {table_key, column_key}:
        table, columns, column = lookup.column_of(model, args)
        del columns[column]
        return texts["column_removed"].format(table=table, column=column) + lookup.counted(
            {counts["relationships"]: _unlink(model, lambda t, c: (t, c) == (table, column))}
        )
    raise SpecError(texts["remove_needs"])


def _unlink(model: dict, gone) -> int:
    held = terms.keys()["relationships"]
    lines = model.get(held) or []
    kept = [line for line in lines if not _touches(line, gone)]
    if held in model:
        model[held] = kept
    return len(lines) - len(kept)


def _touches(line, gone) -> bool:
    match = RELATIONSHIP.match(line) if isinstance(line, str) else None
    return bool(match) and (gone(match.group(1).strip(), match.group(2)) or gone(match.group(4).strip(), match.group(5)))


def set_expression(model: dict, args) -> str:
    arguments, held, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.keys()["expressions"], terms.texts()["edit"]
    args = lookup.operands(args, (arguments["name"], arguments["m"]), ())
    name = lookup.valid_name(args, arguments["name"])
    if not isinstance(model.get(held), dict):
        model[held] = {}
    existed = name in model[held]
    model[held][name] = str(args[arguments["m"]])
    return texts["replaced" if existed else "added"].format(name=name)


def set_scalar(model: dict, args) -> str:
    texts = terms.texts()
    joined = texts["joins"]["list"].join
    args = lookup.operands(args, (), SCALAR_KEYS)
    if not args:
        raise SpecError(texts["edit"]["scalars_needed"].format(keys=joined(sorted(SCALAR_KEYS))))
    bad = [k for k, v in args.items() if isinstance(v, (dict, list)) or v in (None, "")]
    if bad:
        raise SpecError(texts["edit"]["single_value"].format(keys=joined(bad)))
    merged = {**model, **{k: str(v) for k, v in args.items()}}
    model.clear()
    model.update({k: merged[k] for k in sorted(merged, key=lambda k: SCALAR_ORDER.index(k) if k in SCALAR_ORDER else len(SCALAR_ORDER))})
    return joined(texts["edit"]["scalar_set"].format(key=k, value=v) for k, v in args.items())
