from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Column
from . import terms


def parsed_column(table_name: str, column_name: str, spec, context: dict, parent, declared: bool, form: str) -> tuple[Column, dict] | None:
    errors: specyaml.Errors = context["errors"]
    keys, texts, types = terms.keys(), terms.texts()["column"], terms.storage()["column_types"]
    data_types = terms.storage()["data_types"]
    if spec is None or isinstance(spec, str):
        words = (spec or types["string"]).split()
        spec = {keys["type"]: words[0], keys["hidden"]: keys["hidden"] in words[1:]}
    where = terms.member(table_name, column_name)
    if not isinstance(spec, dict):
        errors.add(parent, column_name, texts["shape"].format(where=where, keys=sorted(terms.COLUMN_KEYS)))
        return None
    reported = len(errors.messages)
    problems, raw_type, labels = _column_problems(spec, form, keys, types, texts)
    else_sort = _label_checks(spec, context, labels, raw_type, problems, errors, where, keys, texts, data_types)
    for message in problems:
        errors.add(parent, column_name, texts["prefixed"].format(where=where, message=message))
    if problems or len(errors.messages) > reported:
        return None
    values = {k: v for k, v in spec.items() if k in terms.COLUMN_FIELDS}
    values["type"] = terms.TYPES[raw_type]
    parse_format = None
    if declared and keys["format"] in spec and raw_type in (types["date"], types["datetime"]) and not spec.get(keys["expr"]):
        parse_format = specyaml.raw(spec, keys["format"])
        values.pop("format")
    if raw_type == types["date"] and "format" not in values:
        values["format"] = str(context["rules"]["formats"]["date"])
    if values.get("expr"):
        try:
            values["expr"] = dax.quote_tables(str(values["expr"]), context["names"])
        except SpecError as e:
            errors.add(parent, column_name, texts["prefixed"].format(where=where, message=e))
            return None
        if _row_level(values["expr"], table_name, context["names"]):
            context["row_level"].append(where)
    extra = _column_extra(spec, context, keys, raw_type, parse_format, labels, else_sort)
    return Column(column_name, **values), extra


def _column_problems(spec, form, keys, types, texts) -> tuple[list, str, object]:
    problems = specyaml.unknown_keys(spec, terms.COLUMN_KEYS)
    raw_type = str(spec.get(keys["type"], types["string"])).lower()
    if raw_type not in terms.TYPES:
        problems.append(texts["unknown_type"].format(type=raw_type, types=sorted(set(terms.TYPES))))
    problems += _misplaced(spec, form)
    if keys["expr"] in spec and ({keys["from"], keys["labels"], keys["m"]} & set(spec)):
        problems.append(texts["expr_combined"])
    if keys["m"] in spec and ({keys["from"], keys["labels"]} & set(spec)):
        problems.append(texts["m_combined"])
    if keys["m"] in spec and (isinstance(spec[keys["m"]], (dict, list)) or not str(specyaml.raw(spec, keys["m"]) or "").strip()):
        problems.append(texts["m_needed"])
    if keys["source_type"] in spec and spec[keys["source_type"]] is not True:
        problems.append(texts["source_type_true"])
    converts = keys["format"] in spec and raw_type in (types["date"], types["datetime"])
    if spec.get(keys["source_type"]) is True and (converts or {keys["culture"], keys["m"], keys["expr"], keys["labels"]} & set(spec)):
        problems.append(texts["source_type_combined"])
    labels = spec.get(keys["labels"])
    if labels is not None and (not isinstance(labels, dict) or not labels):
        problems.append(texts["labels_mapping"])
    return problems, raw_type, labels


def _label_checks(spec, context, labels, raw_type, problems, errors, where, keys, texts, data_types) -> str:
    if isinstance(labels, dict):
        for k in labels:
            if isinstance(labels[k], (dict, list)):
                errors.add(labels, k, texts["label_value"].format(where=where, code=k))
            elif specyaml.raw(labels, k) in (None, ""):
                errors.add(labels, k, texts["label_needed"].format(where=where, code=k))
            elif isinstance(labels, specyaml.Mapping) and k in labels.complex:
                errors.add(labels, k, texts["label_code"].format(where=where))
    if keys["else"] in spec and (isinstance(spec[keys["else"]], (dict, list)) or specyaml.raw(spec, keys["else"]) in (None, "")):
        errors.add(spec, keys["else"], texts["else_needed"].format(where=where))
    if labels is not None and terms.TYPES.get(raw_type) != data_types["string"]:
        problems.append(texts["labels_text"])
    else_sort = specyaml.raw(spec, keys["else_sort"]) or str(context["rules"]["model"]["else_sort"])
    if else_sort not in keys["else_sorts"].values():
        problems.append(texts["else_sort"])
    return else_sort


def _column_extra(spec, context, keys, raw_type, parse_format, labels, else_sort) -> dict:
    extra = {
        "from": specyaml.raw(spec, keys["from"]),
        "m": specyaml.raw(spec, keys["m"]) if keys["m"] in spec else None,
        "kind": terms.KINDS[raw_type],
        "culture": specyaml.raw(spec, keys["culture"]) or context["culture"],
        "parse": parse_format,
        "shown": None if parse_format is not None or spec.get(keys["expr"]) else specyaml.raw(spec, keys["format"]),
        "source_type": spec.get(keys["source_type"]) is True,
        "strict": bool(spec.get(keys["strict"])),
        "labels": [(str(k), specyaml.raw(labels, k)) for k in labels] if isinstance(labels, dict) else None,
        "label_map": labels,
        "else": specyaml.raw(spec, keys["else"]),
        "else_sort": else_sort,
    }
    return extra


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
