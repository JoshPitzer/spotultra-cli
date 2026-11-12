from ....errors import SpotUltraError
from ... import specyaml
from .. import declare
from ..semantic import Column, Table
from . import column_spec, member_spec, terms


def parsed_table(table_name: str, spec, context: dict, parent) -> Table | None:
    errors: specyaml.Errors = context["errors"]
    if not isinstance(spec, dict) or ("m" not in spec and "source" not in spec):
        errors.add(parent, table_name, f"table {table_name}: needs `m` (Power Query) or `source:` (a table from spotultra.yaml's source)")
        return None
    if "m" in spec and "source" in spec:
        errors.add(parent, table_name, f"table {table_name}: use either `m` or `source:`, not both")
        return None
    for message in specyaml.unknown_keys(spec, terms.TABLE_KEYS):
        errors.add(parent, table_name, f"table {table_name}: {message}")
    declared = "source" in spec
    column_specs = spec.get("columns") or {}
    parsed = [(name, *found) for name, s in column_specs.items() if (found := column_spec.parsed_column(table_name, name, s, context, column_specs, declared))]
    columns = [c for _, c, _ in parsed]
    taken = {c.name for c in columns}
    plain = [
        {
            "name": c.name,
            "from": extra["from"] or c.name,
            "kind": extra["kind"],
            "culture": extra["culture"],
            "format": extra["parse"],
            "strict": extra["strict"],
        }
        for _, c, extra in parsed
        if declared and not c.expr and not extra["labels"] and extra["m"] is None
    ]
    derived = [
        {"name": c.name, "m": extra["m"], "kind": extra["kind"], "strict": extra["strict"]} for _, c, extra in parsed if declared and extra["m"] is not None
    ]
    links = {c.name: extra["from"] for _, c, extra in parsed if extra["labels"] is not None}
    for _, c, extra in parsed:
        if extra["labels"] is not None and not (not declared and _cycle(table_name, c.name, links, errors, column_specs)):
            columns += _labels(table_name, c, extra, columns, plain, taken, declared, context, column_specs)
    measure_specs = spec.get("measures") or []
    measures = [m for i, s in enumerate(measure_specs) if (m := member_spec.parsed_measure(s, context["names"], context["warnings"], errors, measure_specs, i))]
    m = spec.get("m")
    if declared:
        m = _navigate(table_name, spec, plain, context, parent, derived)
        if m is None:
            return None
    return Table(table_name, m, columns, measures, bool(spec.get("hidden")), spec.get("desc"))


def _navigate(table_name: str, spec: dict, plain: list[dict], context: dict, parent, derived: list[dict] | None = None) -> str | None:
    errors: specyaml.Errors = context["errors"]
    source = context["source"] or {}
    if not source.get("navigate"):
        reason = source.get("error") or "spotultra.yaml has no `source`"
        errors.add(spec, "source", f"table {table_name}: `source:` needs the project's source template: {reason}")
        return None
    value = spec["source"]
    reference = {k: specyaml.raw(value, k) for k in value} if isinstance(value, dict) else specyaml.raw(spec, "source")
    try:
        navigation = source["navigate"](reference)
    except SpotUltraError as e:
        errors.add(spec, "source", f"table {table_name}: {e}")
        return None
    if not plain:
        errors.add(parent, table_name, f"table {table_name}: a `source:` table needs at least one column")
        return None
    return declare.table_m(navigation, plain, derived)


def _labels(
    table_name: str, column: Column, extra: dict, columns: list[Column], plain: list[dict], taken: set[str], declared: bool, context: dict, parent
) -> list[Column]:
    errors: specyaml.Errors = context["errors"]
    origin = extra["from"]
    added: list[Column] = []
    if not origin:
        errors.add(parent, column.name, f"{table_name}[{column.name}]: `labels:` needs `from:` (the code column)")
        return added
    key = next((p for p in plain if p["from"] == origin), None) if declared else None
    if declared and key is None:
        key_name = origin if origin not in taken else f"{origin}{context['rules']['model']['key_suffix']}"
        if key_name in taken:
            errors.add(parent, column.name, f"{table_name}[{column.name}]: cannot add hidden key column '{key_name}': the name is taken")
            return added
        key = {"name": key_name, "from": origin, "kind": "string", "culture": context["culture"], "format": None, "strict": False}
        plain.append(key)
        taken.add(key_name)
        added.append(Column(key_name, "string", hidden=True, folder=str(context["rules"]["model"]["codes_folder"])))
    key_name = key["name"] if key else origin
    key_column = next((c for c in [*columns, *added] if c.name == key_name), None)
    if key_column is None:
        errors.add(parent, column.name, f"{table_name}[{column.name}]: `from: {origin}` is not a column of this table")
        return added
    sort_name = column.sort_by or f"{column.name}{context['rules']['model']['sort_suffix']}"
    if not column.sort_by and sort_name in taken:
        errors.add(parent, column.name, f"{table_name}[{column.name}]: cannot add sort column '{sort_name}': the name is taken; set sort_by")
        return added
    pairs = _typed_keys(f"{table_name}[{column.name}]", extra, key_column.type, declared, errors)
    if pairs is None:
        return added
    label_expr, sort_expr = declare.labels(table_name, key_name, pairs, extra["else"], extra["else_sort"])
    column.expr, column.sort_by = label_expr, sort_name
    if sort_name not in taken:
        taken.add(sort_name)
        added.append(Column(sort_name, "int64", expr=sort_expr, hidden=True, folder=column.folder))
    return added


def _cycle(table_name: str, name: str, links: dict[str, str | None], errors: specyaml.Errors, parent) -> bool:
    seen, current = [name], links.get(name)
    while current in links:
        if current in seen:
            path = " -> ".join([*seen, current])
            errors.add(parent, name, f"{table_name}[{name}]: `from:` makes a cycle ({path}); `from` must lead to the code column")
            return True
        seen.append(current)
        current = links[current]
    return False


def _typed_keys(where: str, extra: dict, key_type: str, declared: bool, errors: specyaml.Errors) -> list[tuple[str, str]] | None:
    mapping = extra["label_map"]
    pairs, seen, failed = [], {}, False
    for raw, label in extra["labels"]:
        try:
            literal, typed = declare.key(raw, key_type, blank_allowed=not declared)
        except ValueError as e:
            errors.add(mapping, raw, f"{where}: {e}")
            failed = True
            continue
        if typed in seen:
            same = "differ only in case, and the model matches text without case" if key_type == "string" else f"are the same {key_type} value"
            errors.add(mapping, raw, f"{where}: label codes '{seen[typed]}' and '{raw}' {same}; keep one")
            failed = True
            continue
        seen[typed] = raw
        pairs.append((literal, label))
    return None if failed else pairs
