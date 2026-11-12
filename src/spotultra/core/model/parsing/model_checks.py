from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Model, Table


def check_model(model: Model, spec: dict, measures_table: str, errors: specyaml.Errors) -> None:
    columns = model.columns()
    names = [t.name for t in model.tables]
    column_names: dict[str, str] = {}
    for t in model.tables:
        for c in t.columns:
            if t.name != measures_table:
                column_names.setdefault(c.name.lower(), f"{t.name}[{c.name}]")
    seen: set[str] = set()
    for t in model.tables:
        column_specs = (spec["tables"].get(t.name) or {}).get("columns") or {} if t.name in spec["tables"] else {}
        for c in t.columns:
            if c.sort_by and (t.name, c.sort_by) not in columns:
                errors.add(column_specs, c.name, f"{t.name}[{c.name}]: sort_by column '{c.sort_by}' is not in the table")
            elif c.sort_by:
                sorter = next(s for s in t.columns if s.name == c.sort_by)
                if sorter.expr and c.name.lower() in _columns_mentioned(sorter.expr, names):
                    errors.add(
                        column_specs,
                        c.name,
                        f"{t.name}[{c.name}]: sort_by column '{c.sort_by}' is computed from {t.name}[{c.name}], a circular dependency the engine "
                        "rejects at refresh; sort by a column that does not depend on it",
                    )
        measure_specs = (
            spec["measures"] if t.name == measures_table and t.name not in spec["tables"] else (spec["tables"].get(t.name) or {}).get("measures") or []
        )
        for i, m in enumerate(t.measures):
            if m.name in seen:
                taken = f"; SpotUltra adds '{m.name}' as the card companion of '{m.zero_for}', so rename the authored measure" if m.zero_for else ""
                errors.add(measure_specs, min(i, len(measure_specs) - 1), f"duplicate measure: {m.name}{taken}")
            elif m.name.lower() in column_names:
                errors.add(
                    measure_specs,
                    min(i, len(measure_specs) - 1),
                    f"measure '{m.name}' has the name of column {column_names[m.name.lower()]}; the engine refuses a measure named like a column at deploy, "
                    "so rename one of them",
                )
            seen.add(m.name)
    for i, r in enumerate(model.relationships):
        for side in ((r.from_table, r.from_column), (r.to_table, r.to_column)):
            if side not in columns:
                errors.add(spec.get("relationships"), i, f"relationship column not found: {side[0]}[{side[1]}]")


def builds_on_dax_columns(where: str, tables: list[Table], names: list[str]) -> bool:
    table_name, _, column_name = where[:-1].rpartition("[")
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
