import copy

from ...errors import SpecError
from .editing import changes, relationships, renames
from .parsing import terms

OPERATIONS = {
    "rename_table": renames.rename_table,
    "rename_column": renames.rename_column,
    "set_measure": changes.set_measure,
    "set_column": changes.set_column,
    "unset_column": changes.unset_column,
    "put_column": changes.put_column,
    "put_table": changes.put_table,
    "remove": changes.remove,
    "activate": relationships.activate,
    "deactivate": relationships.deactivate,
    "add_relationship": relationships.add_relationship,
    "remove_relationship": relationships.remove_relationship,
    "set_expression": changes.set_expression,
    "set": changes.set_scalar,
}
FORMS = {
    "rename_table": "{from, to}",
    "rename_column": "{table, from, to}",
    "set_measure": "{name, expr, format, folder, desc, hidden}",
    "set_column": "{table, column, <column keys>}",
    "unset_column": "{table, column, keys: [...]}",
    "put_column": "{table, column, <column entry>}",
    "put_table": terms.texts()["edit"]["put_table"].format(forms=terms.texts()["joins"]["either"].join(terms.keys()["forms"])),
    "remove": "{table} or {table, column} or {measure}",
    "activate": '"A[x] -> B[y]"',
    "deactivate": '"A[x] -> B[y]"',
    "add_relationship": '"A[x] -> B[y] [inactive]"',
    "remove_relationship": '"A[x] -> B[y]"',
    "set_expression": "{name, m}",
    "set": "{name, culture, measures_table}",
}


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
