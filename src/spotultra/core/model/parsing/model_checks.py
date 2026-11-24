from .... import config, datafiles
from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Model, Table
from . import terms


def check_names(model: Model, spec: dict, measures_table: str, errors: specyaml.Errors) -> None:
    keys, texts = terms.keys(), terms.texts()["model"]
    tables = spec[keys["tables"]]
    column_names = {c.name.lower(): terms.member(t.name, c.name) for t in reversed(model.tables) if t.name in tables for c in reversed(t.columns)}
    seen: set[str] = set()
    for t in model.tables:
        own, top = _measure_specs(t, spec, measures_table)
        for i, m in enumerate(t.measures):
            holder, index = _placed(own, top, i)
            if m.name in seen:
                taken = texts["companion_taken"].format(name=m.name, zero_for=m.zero_for) if m.zero_for else ""
                errors.add(holder, index, texts["duplicate_measure"].format(name=m.name, taken=taken))
            elif m.name.lower() in column_names:
                errors.add(holder, index, texts["measure_named_column"].format(name=m.name, column=column_names[m.name.lower()]))
            seen.add(m.name)


def check_model(model: Model, spec: dict, measures_table: str, errors: specyaml.Errors) -> None:
    columns = model.columns()
    names = [t.name for t in model.tables]
    keys, texts = terms.keys(), terms.texts()["model"]
    tables = spec[keys["tables"]]
    for t in model.tables:
        column_specs = (tables.get(t.name) or {}).get(keys["columns"]) or {} if t.name in tables else {}
        for c in t.columns:
            where = terms.member(t.name, c.name)
            if c.sort_by and (t.name, c.sort_by) not in columns:
                errors.add(column_specs, c.name, texts["sort_missing"].format(where=where, sort_by=c.sort_by))
            elif c.sort_by:
                sorter = next(s for s in t.columns if s.name == c.sort_by)
                if sorter.expr and c.name.lower() in _columns_mentioned(sorter.expr, names):
                    errors.add(column_specs, c.name, texts["sort_circular"].format(where=where, sort_by=c.sort_by))
    for i, r in enumerate(model.relationships):
        for side in ((r.from_table, r.from_column), (r.to_table, r.to_column)):
            if side not in columns:
                errors.add(spec.get(keys["relationships"]), i, texts["relationship_column"].format(where=terms.member(*side)))
    _expressions(model, spec, errors)
    _fields(model, spec, errors)


def _fields(model: Model, spec: dict, errors: specyaml.Errors) -> None:
    keys, template = terms.keys(), terms.texts()["table"]["field_unknown"]
    names = [t.name for t in model.tables]
    columns = {(t.casefold(), c.casefold()) for t, c in model.columns()}
    measures = {m.casefold(): t.casefold() for m, t in model.measures().items()}
    for t in model.tables:
        entries = (spec[keys["tables"]].get(t.name) or {}).get(keys["fields"]) if t.fields else None
        for i, (field, _) in enumerate(t.fields or []):
            if not _known(field, names, columns, measures):
                errors.add(entries, i, template.format(table=t.name, field=field))


def _known(field: str, names: list[str], columns: set[tuple[str, str]], measures: dict[str, str]) -> bool:
    try:
        found = dax.references(field, names)
        rest = [text for kind, text in dax.pieces(field, names) if kind != "bracket" and text.strip()]
    except SpecError:
        return False
    pairs = [*((t.casefold(), c.casefold()) for t, c in found["qualified"]), *((None, b.casefold()) for b in found["bare"])]
    if len(pairs) != 1 or len(rest) != sum(owner is not None for owner, _ in pairs):
        return False
    owner, name = pairs[0]
    return (owner, name) in columns or (name in measures and owner in (None, measures[name]))


def _measure_specs(t: Table, spec: dict, measures_table: str) -> tuple[list, list]:
    keys = terms.keys()
    tables = spec[keys["tables"]]
    own = (tables.get(t.name) or {}).get(keys["measures"]) or [] if t.name in tables else []
    top = spec.get(keys["measures"]) or [] if t.name == measures_table else []
    return own, top


def _placed(own: list, top: list, i: int) -> tuple[list, int]:
    if i < len(own) or not top:
        return own, min(i, len(own) - 1)
    return top, min(i - len(own), len(top) - 1)


def _expressions(model: Model, spec: dict, errors: specyaml.Errors) -> None:
    keys, texts, source = terms.keys(), terms.texts()["table"], terms.source_name()
    tables = spec[keys["tables"]]
    for t in model.tables:
        if t.expression is None or t.expression in model.expressions:
            continue
        given = tables.get(t.name)
        holder, key = (given, keys["expression"]) if isinstance(given, dict) and keys["expression"] in given else (tables, t.name)
        template = texts["expression_no_source"] if t.expression == source else texts["expression_unknown"]
        errors.add(holder, key, template.format(table=t.name, expression=t.expression, source=source))


def builds_on_dax_columns(where: str, tables: list[Table], names: list[str]) -> bool:
    table_name, _, column_name = where[:-1].rpartition(config.data(*datafiles.LANGUAGES_DAX)["syntax"]["bracket"])
    table = next((t for t in tables if t.name == table_name), None)
    column = next((c for c in table.columns if c.name == column_name), None) if table else None
    if column is None or not column.expr:
        return False
    dax_columns = {c.name.lower() for c in table.columns if c.expr and c.name != column.name}
    return bool(dax_columns & _columns_mentioned(column.expr, names))


def _columns_mentioned(expr: str, names: list[str]) -> set[str]:
    try:
        found = dax.references(expr, names)
    except SpecError:
        return set()
    return {c.lower() for _, c in found["qualified"]} | {b.lower() for b in found["bare"]}
