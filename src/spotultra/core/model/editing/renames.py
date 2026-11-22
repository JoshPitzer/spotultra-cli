from .. import declare
from ..parsing import terms
from . import lookup, references


def rename_table(model: dict, args) -> str:
    args = lookup.operands(args, ("from", "to"), ())
    old, new = lookup.table_of(model, args["from"])[0], lookup.valid_name(args, "to")
    lookup.require_free(lookup.names_of(model), new, old, "table")
    names = [*lookup.names_of(model), new]
    model["tables"] = {new if k == old else k: v for k, v in lookup.tables_of(model).items()}
    held = terms.keys()["measures_table"]
    if model.get(held) == old:
        model[held] = new
    relationships = references.relink(model, lambda t, c: (new if t == old else t, c))

    def table_ref(name: str, quoted: bool) -> str | None:
        return references.name_token(new, quoted) if name.casefold() == old.casefold() else None

    expressions = references.rewrite_dax(model, lambda expr, _: references.rewrite(expr, names, table_ref, lambda q, c: None))
    return f"{old} -> {new}" + lookup.counted({"relationships": relationships, "expressions": expressions})


def rename_column(model: dict, args) -> str:
    args = lookup.operands(args, ("table", "from", "to"), ())
    table, columns, old = lookup.column_of(model, {"table": args["table"], "column": args["from"]})
    new, spec = lookup.valid_name(args, "to"), lookup.tables_of(model)[table]
    lookup.require_free(columns, new, old, f"column of {table}")
    entry, note = lookup.entry_of(columns[old]), ""
    bound = not entry.get("expr") and "labels" not in entry
    if bound and terms.reads(spec) and terms.keys()["from"] not in entry:
        source = terms.own_source(spec, old)
        entry, note = {terms.keys()["from"]: source, **entry}, terms.texts()["edit"]["keeps_source"].format(source=source)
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
    relationships = references.relink(model, lambda t, c: (t, new if t == table and c == old else c))
    measured = {str(m[0][m[1]]["name"]).casefold() for m in lookup.measures_of(model)}
    names = lookup.names_of(model)

    def column_ref(owner):
        def change(qualifier: str | None, name: str) -> str | None:
            if name.casefold() != old.casefold():
                return None
            same = qualifier.casefold() == table.casefold() if qualifier is not None else owner == table and old.casefold() not in measured
            return new if same else None

        return change

    expressions = references.rewrite_dax(model, lambda expr, owner: references.rewrite(expr, names, lambda n, q: None, column_ref(owner)))
    counts = {"relationships": relationships, "expressions": expressions, "column references": sorts}
    return f"{table}[{old}] -> {table}[{new}]" + lookup.counted(counts) + note
