from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Column
from . import terms


def parsed_column(table_name: str, column_name: str, spec, context: dict, parent, declared: bool, form: str) -> tuple[Column, dict] | None:
    errors: specyaml.Errors = context["errors"]
    if spec is None or isinstance(spec, str):
        words = (spec or "string").split()
        spec = {"type": words[0], "hidden": "hidden" in words[1:]}
    if not isinstance(spec, dict):
        errors.add(parent, column_name, f"{table_name}[{column_name}]: use a type name or a mapping of {sorted(terms.COLUMN_KEYS)}")
        return None
    where = f"{table_name}[{column_name}]"
    reported = len(errors.messages)
    problems = specyaml.unknown_keys(spec, terms.COLUMN_KEYS)
    raw_type = str(spec.get("type", "string")).lower()
    if raw_type not in terms.TYPES:
        problems.append(f"unknown type {raw_type}; use one of {sorted(set(terms.TYPES))}")
    problems += _misplaced(spec, form)
    if "expr" in spec and ({"from", "labels", "m"} & set(spec)):
        problems.append("`expr` cannot be combined with `from:`, `labels:` or `m:`")
    if "m" in spec and ({"from", "labels"} & set(spec)):
        problems.append("`m:` cannot be combined with `from:` or `labels:`")
    if "m" in spec and (isinstance(spec["m"], (dict, list)) or not str(specyaml.raw(spec, "m") or "").strip()):
        problems.append("`m:` needs one Power Query expression over the table's columns, such as '[Amount] > 100'")
    labels = spec.get("labels")
    if labels is not None and (not isinstance(labels, dict) or not labels):
        problems.append("`labels:` must be a mapping of code: label")
    if isinstance(labels, dict):
        for k in labels:
            if isinstance(labels[k], (dict, list)):
                errors.add(labels, k, f"{where}: label for '{k}' must be a single value")
            elif specyaml.raw(labels, k) in (None, ""):
                errors.add(labels, k, f"{where}: label code '{k}' needs a label")
            elif isinstance(labels, specyaml.Mapping) and k in labels.complex:
                errors.add(labels, k, f"{where}: a label code must be a single value")
    if "else" in spec and (isinstance(spec["else"], (dict, list)) or specyaml.raw(spec, "else") in (None, "")):
        errors.add(spec, "else", f"{where}: `else` needs a single label")
    if labels is not None and terms.TYPES.get(raw_type) != "string":
        problems.append("a `labels:` column is a text column; omit `type` or use string")
    else_sort = specyaml.raw(spec, "else_sort") or str(context["rules"]["model"]["else_sort"])
    if else_sort not in ("first", "last"):
        problems.append("`else_sort` must be first or last")
    for message in problems:
        errors.add(parent, column_name, f"{where}: {message}")
    if problems or len(errors.messages) > reported:
        return None
    values = {k: v for k, v in spec.items() if k in terms.COLUMN_FIELDS}
    values["type"] = terms.TYPES[raw_type]
    parse_format = None
    if declared and "format" in spec and raw_type in ("date", "datetime") and not spec.get("expr"):
        parse_format = specyaml.raw(spec, "format")
        values.pop("format")
    if raw_type == "date" and "format" not in values:
        values["format"] = str(context["rules"]["formats"]["date"])
    if values.get("expr"):
        try:
            values["expr"] = dax.quote_tables(str(values["expr"]), context["names"])
        except SpecError as e:
            errors.add(parent, column_name, f"{where}: {e}")
            return None
        if _row_level(values["expr"], table_name, context["names"]):
            context["row_level"].append(where)
    extra = {
        "from": specyaml.raw(spec, "from"),
        "m": specyaml.raw(spec, "m") if "m" in spec else None,
        "kind": terms.KINDS[raw_type],
        "culture": specyaml.raw(spec, "culture") or context["culture"],
        "parse": parse_format,
        "strict": bool(spec.get("strict")),
        "labels": [(str(k), specyaml.raw(labels, k)) for k in labels] if isinstance(labels, dict) else None,
        "label_map": labels,
        "else": specyaml.raw(spec, "else"),
        "else_sort": else_sort,
    }
    return Column(column_name, **values), extra


def _misplaced(spec: dict, form: str) -> list[str]:
    keys, texts = terms.keys(), terms.texts()["column"]
    forms, labelled = keys["forms"], keys["labels"] in spec
    groups: dict[tuple[str, ...], list[str]] = {}
    for key in spec:
        holders = tuple(f for f, shape in forms.items() if key in shape["columns"])
        if holders and form not in holders and not (labelled and key in keys["with_labels"]):
            groups.setdefault(holders, []).append(key)
    return [
        texts["misplaced_labels" if set(found) & set(keys["with_labels"]) else "misplaced"].format(forms=terms.either(holders), keys=terms.named(sorted(found)))
        for holders, found in groups.items()
    ]


def _row_level(expr: str, table_name: str, names: list[str]) -> bool:
    try:
        found = dax.references(expr, names)
    except SpecError:
        return False
    if any(t.lower() != table_name.lower() for t, _ in found["qualified"]) or found["bare"]:
        return False
    words = {text.lower() for kind, _, text in dax.tokens(expr) if kind == "word"}
    return not (words & terms.MODEL_FUNCTIONS)
