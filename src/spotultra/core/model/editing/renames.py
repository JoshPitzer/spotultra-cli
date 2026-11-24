from .... import config, datafiles
from .. import declare
from ..parsing import terms
from . import lookup, references


def rename_table(model: dict, args) -> str:
    arguments, keys, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.keys(), terms.texts()["edit"]
    args = lookup.operands(args, (arguments["from"], arguments["to"]), ())
    old, new = lookup.table_of(model, args[arguments["from"]])[0], lookup.valid_name(args, arguments["to"])
    lookup.require_free(lookup.names_of(model), new, old, texts["what"]["table"])
    names = [*lookup.names_of(model), new]
    model[keys["tables"]] = {new if k == old else k: v for k, v in lookup.tables_of(model).items()}
    held = keys["measures_table"]
    if model.get(held) == old:
        model[held] = new
    relationships = references.relink(model, lambda t, c: (new if t == old else t, c))

    def table_ref(name: str, quoted: bool) -> str | None:
        return references.name_token(new, quoted) if name.casefold() == old.casefold() else None

    expressions = references.rewrite_dax(model, lambda expr, _: references.rewrite(expr, names, table_ref, lambda q, c: None))
    counts = texts["counts"]
    return texts["table_renamed"].format(old=old, new=new) + lookup.counted({counts["relationships"]: relationships, counts["expressions"]: expressions})


def rename_column(model: dict, args) -> str:
    arguments, keys, texts = config.data(*datafiles.MODEL_EDIT)["arguments"], terms.keys(), terms.texts()["edit"]
    args = lookup.operands(args, (arguments["table"], arguments["from"], arguments["to"]), ())
    table, columns, old = lookup.column_of(model, {arguments["table"]: args[arguments["table"]], arguments["column"]: args[arguments["from"]]})
    new, spec = lookup.valid_name(args, arguments["to"]), lookup.tables_of(model)[table]
    lookup.require_free(columns, new, old, texts["what"]["column"].format(table=table))
    entry, note = lookup.entry_of(columns[old]), ""
    bound = not entry.get(keys["expr"]) and keys["labels"] not in entry
    if bound and terms.reads(spec) and keys["from"] not in entry:
        source = terms.own_source(spec, old)
        entry, note = {keys["from"]: source, **entry}, texts["keeps_source"].format(source=source)
    elif bound and isinstance(spec.get(keys["m"]), str):
        spec[keys["m"]], note = declare.renamed(spec[keys["m"]], old, new), texts["m_renames"]
    columns[old] = entry
    spec[keys["columns"]] = {new if k == old else k: v for k, v in columns.items()}
    sort_by = keys["sort_by"]
    held = (sort_by,) if keys["source"] in spec else (sort_by, keys["from"])
    sorts = 0
    for c in spec[keys["columns"]].values():
        for key in held:
            if isinstance(c, dict) and c.get(key) == old and (key == sort_by or keys["labels"] in c):
                c[key], sorts = new, sorts + 1
    relationships = references.relink(model, lambda t, c: (t, new if t == table and c == old else c))
    measured = {str(m[0][m[1]][keys["name"]]).casefold() for m in lookup.measures_of(model)}
    names = lookup.names_of(model)

    def column_ref(owner):
        def change(qualifier: str | None, name: str) -> str | None:
            if name.casefold() != old.casefold():
                return None
            same = qualifier.casefold() == table.casefold() if qualifier is not None else owner == table and old.casefold() not in measured
            return new if same else None

        return change

    expressions = references.rewrite_dax(model, lambda expr, owner: references.rewrite(expr, names, lambda n, q: None, column_ref(owner)))
    counts = texts["counts"]
    found = {counts["relationships"]: relationships, counts["expressions"]: expressions, counts["column_references"]: sorts}
    return texts["column_renamed"].format(table=table, old=old, new=new) + lookup.counted(found) + note
