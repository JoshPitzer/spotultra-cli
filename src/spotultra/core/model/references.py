from ... import config, datafiles
from ...errors import SpecError
from .. import dax
from .semantic import Model


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_MODEL)["references"]


def resolve(model: Model, locations: dict, errors: list[str], warnings: list[str]) -> None:
    for key, owner, expr, rows in _expressions(model):
        expression(model, locations.get(key, ""), owner, expr, errors, warnings, rows)


def _expressions(model: Model):
    texts = _texts()
    for t in model.tables:
        if t.dax:
            yield ("table", t.name), texts["table_owner"].format(name=t.name), t.dax, True
        for m in t.measures:
            yield ("measure", m.name), texts["measure_owner"].format(name=m.name), m.expr, False
        for c in t.columns:
            if c.expr:
                yield (t.name, c.name), config.data(*datafiles.LANGUAGES_DAX)["references"]["member"].format(table=t.name, column=c.name), c.expr, True


def expression(model: Model, where: str, owner: str, expr: str, errors: list[str], warnings: list[str], rows: bool = True) -> None:
    texts = _texts()
    prefix = texts["located"].format(where=where, owner=owner) if where else owner
    names = [t.name for t in model.tables]
    by_lower = {n.lower(): n for n in names}
    columns = {(t.lower(), c.lower()) for t, c in model.columns()}
    measures = {name.lower(): table.lower() for name, table in model.measures().items()}
    column_names = {c.lower() for _, c in model.columns()}
    try:
        found = dax.references(expr, names)
    except SpecError as e:
        errors.append(texts["unparsed"].format(prefix=prefix, error=e))
        return
    for name in dax.reserved_variables(expr):
        errors.append(texts["reserved_variable"].format(prefix=prefix, name=name))
    for table_name, name in found["qualified"]:
        key = table_name.lower()
        if key not in by_lower:
            errors.append(texts["unknown_table"].format(prefix=prefix, table=table_name, name=name))
        elif (key, name.lower()) not in columns and measures.get(name.lower()) != key:
            errors.append(texts["unknown_column"].format(prefix=prefix, table=by_lower[key], name=name))
    for table_name, name in [] if rows else found["unwrapped"]:
        if (table_name.lower(), name.lower()) in columns and measures.get(name.lower()) != table_name.lower():
            errors.append(texts["no_row_context"].format(prefix=prefix, table=by_lower[table_name.lower()], name=name))
    strings = {s.lower() for s in found["strings"]}
    for name in found["bare"]:
        if found["constructed"] and dax.constructed_column(name):
            continue
        if name.lower() not in measures and name.lower() not in column_names and name.lower() not in strings:
            warnings.append(texts["unknown_reference"].format(prefix=prefix, name=name))
