from .... import config
from ....errors import SpecError, SpotUltraError
from ... import dax, specyaml
from .. import declare
from ..semantic import Column, RefreshPolicy, Table
from . import column_spec, member_spec, policy_spec, terms


def parsed_table(table_name: str, spec, context: dict, parent) -> Table | None:
    errors: specyaml.Errors = context["errors"]
    form = _form(table_name, spec, errors, parent)
    if form is None:
        return None
    _form_keys(table_name, spec, form, errors)
    mode = _mode(table_name, spec, form, errors)
    read = _entity(table_name, spec, form, errors)
    calculation = _dax(table_name, spec, form, context), _fields(table_name, spec, form, errors)
    table = _parsed(table_name, spec, context, parent, form)
    if table is not None:
        table.mode = mode
        table.dax, table.fields = calculation
    if table is not None and form == terms.keys()["fields"]:
        table.columns = parameter_columns(table_name)
    if table is not None and read is not None:
        table.entity, table.schema, table.expression = read
    return table


def _form(table_name: str, spec, errors: specyaml.Errors, parent) -> str | None:
    form = terms.form_of(spec)
    if form is not None:
        return form
    texts, forms, given = terms.texts(), terms.keys()["forms"], terms.given_forms(spec)
    described = texts["joins"]["list"].join(texts["forms"][f] for f in forms)
    template = texts["table"]["form_several"] if given else texts["table"]["form_none"]
    errors.add(parent, table_name, template.format(table=table_name, described=described, forms=terms.named(forms), given=terms.named(given)))
    return None


def _form_keys(table_name: str, spec: dict, form: str, errors: specyaml.Errors) -> None:
    forms, texts = terms.keys()["forms"], terms.texts()["table"]
    refused = forms[form].get("refuses", [])
    for key in spec:
        holders = [f for f, shape in forms.items() if key in shape["keys"]]
        if holders and form not in holders:
            errors.add(spec, key, texts["key_needs_form"].format(table=table_name, key=terms.either([key]), forms=terms.either(holders)))
        elif key in refused:
            errors.add(spec, key, texts["form_refuses"].format(table=table_name, key=terms.either([key]), form=terms.either([form])))


def _mode(table_name: str, spec: dict, form: str, errors: specyaml.Errors) -> str | None:
    keys, texts, words = terms.keys(), terms.texts()["table"], terms.storage()
    modes, shape = words["modes"], keys["forms"][form]
    default = modes[words["kinds"][shape["kind"]]["mode"]] if shape.get("kind") else None
    given = specyaml.raw(spec, keys["mode"])
    if given is None:
        return default
    named = next((k for k, v in modes.items() if v == given), None)
    holders = keys["mode_forms"].get(named)
    allowed = shape.get("modes", modes)
    if not allowed:
        message = texts["mode_none"].format(table=table_name, form=terms.either([form]), default=default)
    elif named is None:
        message = texts["mode_unknown"].format(table=table_name, mode=given, modes=terms.listed(modes.values()))
    elif holders is not None and form not in holders:
        message = texts["mode_needs_form"].format(table=table_name, mode=given, forms=terms.either(holders))
    elif named not in allowed:
        taken = terms.listed(modes[k] for k in shape["modes"])
        message = texts["form_modes"].format(table=table_name, form=terms.either([form]), modes=taken, default=default)
    else:
        return given
    errors.add(spec, keys["mode"], message)
    return None


def _entity(table_name: str, spec: dict, form: str, errors: specyaml.Errors) -> tuple[str | None, str | None, str] | None:
    keys = terms.keys()
    if form != keys["entity"]:
        return None
    named = (keys["entity"], keys["schema"], keys["expression"])
    for key in named:
        if key in spec and not _text(spec, key):
            errors.add(spec, key, terms.texts()["table"]["value_needed"].format(table=table_name, key=terms.either([key])))
    entity, schema, expression = (specyaml.raw(spec, key) for key in named)
    return entity, schema, expression or terms.source_name()


def _text(container: dict, key: str) -> bool:
    value = specyaml.raw(container, key)
    return not isinstance(container.get(key), (dict, list)) and value is not None and bool(value.strip())


def _dax(table_name: str, spec: dict, form: str, context: dict) -> str | None:
    key, texts = terms.keys()["dax"], terms.texts()["table"]
    if form != key:
        return None
    if not _text(spec, key):
        context["errors"].add(spec, key, texts["dax_needed"].format(table=table_name, key=terms.either([key])))
        return None
    try:
        return dax.quote_tables(specyaml.raw(spec, key), context["names"])
    except SpecError as e:
        context["errors"].add(spec, key, texts["dax_unparsed"].format(table=table_name, key=terms.either([key]), error=e))
        return None


def _fields(table_name: str, spec: dict, form: str, errors: specyaml.Errors) -> list[tuple[str, str | None]] | None:
    keys, texts = terms.keys(), terms.texts()["table"]
    if form != keys["fields"]:
        return None
    entries = spec[keys["fields"]]
    words = dict(table=table_name, key=terms.either([keys["fields"]]), field=terms.either([keys["field"]]), label=terms.either([keys["label"]]))
    if not isinstance(entries, list) or not entries:
        errors.add(spec, keys["fields"], texts["fields_list"].format(**words))
        return None
    pairs = [_entry(entry, keys) for entry in entries]
    for i, pair in enumerate(pairs):
        if pair is None:
            errors.add(entries, i, texts["field_entry"].format(**words))
    return None if None in pairs else pairs


def _entry(entry, keys: dict) -> tuple[str, str | None] | None:
    field, label = keys["field"], keys["label"]
    if not isinstance(entry, dict) or specyaml.unknown_keys(entry, {field, label}) or not _text(entry, field):
        return None
    if label in entry and not _text(entry, label):
        return None
    return specyaml.raw(entry, field), specyaml.raw(entry, label)


def parameter_columns(table_name: str) -> list[Column]:
    return [_parameter_column(table_name, column) for column in terms.storage()["field_parameter"]["columns"].values()]


def _parameter_column(table_name: str, column: dict) -> Column:
    props = column["properties"]
    return Column(column["name"].format(table=table_name), terms.TYPES[column["kind"]], hidden=bool(props.get("isHidden")), format=props.get("formatString"))


def _unfolded(table_name: str, column_specs: dict, parsed: list, context: dict) -> None:
    key, texts = terms.keys()["strict"], terms.texts()
    found = [name for name, s in column_specs.items() if isinstance(s, dict) and key in s]
    if found:
        context["warnings"].append(texts["table"]["strict"].format(table=table_name, columns=config.listed(found)))
    for _, c, extra in parsed:
        if extra["parse"] is not None and extra["m"] is None:
            context["warnings"].append(texts["column"]["no_fold"].format(table=table_name, column=c.name))


def _reading(table_name: str, form: str, parsed: list, declared: bool, errors: specyaml.Errors, parent) -> bool:
    keys = terms.keys()
    shape = keys["forms"][form]
    if declared or keys["from"] not in shape["columns"]:
        return True
    reading = [(c, extra) for _, c, extra in parsed if not c.expr and extra["labels"] is None]
    for c, extra in reading:
        c.source = extra["from"] if shape.get("bracketed") else extra["from"] or c.name
    if reading or not shape.get("needs_columns"):
        return True
    errors.add(parent, table_name, terms.texts()["table"]["needs_columns"].format(table=table_name, form=terms.either([form])))
    return False


def _parsed(table_name: str, spec: dict, context: dict, parent, form: str) -> Table | None:
    errors: specyaml.Errors = context["errors"]
    keys, texts = terms.keys(), terms.texts()["table"]
    for message in specyaml.unknown_keys(spec, terms.TABLE_KEYS):
        errors.add(parent, table_name, texts["prefixed"].format(table=table_name, message=message))
    declared = keys["source"] in spec
    column_specs = spec.get(keys["columns"]) or {}
    parsed = [
        (name, *found) for name, s in column_specs.items() if (found := column_spec.parsed_column(table_name, name, s, context, column_specs, declared, form))
    ]
    columns = [c for _, c, _ in parsed]
    for _, c, extra in parsed:
        extra["key"] = extra["shown"] if declared and extra["shown"] is not None and declare.key_pattern(extra["kind"], str(extra["shown"])) else None
        if extra["key"] is not None:
            c.format = None
    taken = {c.name for c in columns}
    plain = [
        {
            "name": c.name,
            "from": extra["from"] or c.name,
            "kind": extra["kind"],
            "culture": extra["culture"],
            "format": extra["parse"],
            "key": extra["key"],
            "source_type": extra["source_type"],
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
    if declared:
        _unfolded(table_name, column_specs, parsed, context)
    if not _reading(table_name, form, parsed, declared, errors, parent):
        return None
    measure_specs = spec.get(keys["measures"]) or []
    measures = [m for i, s in enumerate(measure_specs) if (m := member_spec.parsed_measure(s, context["names"], context["warnings"], errors, measure_specs, i))]
    refresh = policy_spec.parsed_policy(table_name, spec, declared, context)
    m = spec.get(keys["m"])
    if declared:
        m = _navigate(table_name, spec, plain, context, parent, derived, refresh)
        if m is None:
            return None
    return Table(table_name, m, columns, measures, bool(spec.get(keys["hidden"])), spec.get(keys["desc"]), policy=refresh)


def _navigate(
    table_name: str, spec: dict, plain: list[dict], context: dict, parent, derived: list[dict] | None = None, refresh: RefreshPolicy | None = None
) -> str | None:
    errors: specyaml.Errors = context["errors"]
    key, texts = terms.keys()["source"], terms.texts()["table"]
    source = context["source"] or {}
    if not source.get("navigate"):
        reason = source.get("error") or texts["no_source"]
        errors.add(spec, key, texts["source_template"].format(table=table_name, reason=reason))
        return None
    value = spec[key]
    reference = {k: specyaml.raw(value, k) for k in value} if isinstance(value, dict) else specyaml.raw(spec, key)
    named = terms.keys()["from_source"]
    chosen = specyaml.raw(spec, named) if named in spec else None
    if named in spec and not _text(spec, named):
        errors.add(spec, named, texts["value_needed"].format(table=table_name, key=terms.either([named])))
        return None
    try:
        navigation = source["navigate"](reference, None, chosen) if chosen is not None else source["navigate"](reference)
    except SpotUltraError as e:
        errors.add(spec, named if chosen is not None and named in spec else key, texts["prefixed"].format(table=table_name, message=e))
        return None
    if not plain:
        errors.add(parent, table_name, texts["source_columns"].format(table=table_name))
        return None
    _unlisted(table_name, reference, plain, source, context, chosen)
    if refresh is None:
        return declare.table_m(navigation, plain, derived)
    bounds = policy_spec.bounds(table_name, spec, refresh, plain, errors)
    return None if bounds is None else declare.table_m(navigation, plain, derived, refresh.filter, bounds)


def _unlisted(table_name: str, reference, plain: list[dict], source: dict, context: dict, chosen: str | None = None) -> None:
    texts = terms.texts()["table"]
    origins = [p["from"] for p in plain]
    found = source.get("unlisted")
    missing = (found(reference, origins, chosen) if chosen is not None else found(reference, origins)) if found else []
    if missing is None:
        context["warnings"].append(texts["source_unprofiled"].format(table=table_name))
    elif missing:
        context["warnings"].append(texts["from_unprofiled"].format(table=table_name, columns=terms.listed(missing)))


def _labels(
    table_name: str, column: Column, extra: dict, columns: list[Column], plain: list[dict], taken: set[str], declared: bool, context: dict, parent
) -> list[Column]:
    errors: specyaml.Errors = context["errors"]
    texts, words, where = terms.texts()["table"], terms.storage(), terms.member(table_name, column.name)
    origin = extra["from"]
    added: list[Column] = []
    if not origin:
        errors.add(parent, column.name, texts["labels_from"].format(where=where))
        return added
    key = next((p for p in plain if p["from"] == origin), None) if declared else None
    if declared and key is None:
        key_name = origin if origin not in taken else f"{origin}{context['rules']['model']['key_suffix']}"
        if key_name in taken:
            errors.add(parent, column.name, texts["key_taken"].format(where=where, key=key_name))
            return added
        key = {"name": key_name, "from": origin, "kind": words["column_types"]["string"], "culture": context["culture"], "format": None, "strict": False}
        plain.append(key)
        taken.add(key_name)
        added.append(Column(key_name, words["data_types"]["string"], hidden=True, folder=str(context["rules"]["model"]["codes_folder"])))
    key_name = key["name"] if key else origin
    key_column = next((c for c in [*columns, *added] if c.name == key_name), None)
    if key_column is None:
        errors.add(parent, column.name, texts["from_unknown"].format(where=where, origin=origin))
        return added
    sort_name = column.sort_by or f"{column.name}{context['rules']['model']['sort_suffix']}"
    if not column.sort_by and sort_name in taken:
        errors.add(parent, column.name, texts["sort_taken"].format(where=where, sort=sort_name))
        return added
    pairs = _typed_keys(where, extra, key_column.type, declared, errors)
    if pairs is None:
        return added
    label_expr, sort_expr = declare.labels(table_name, key_name, pairs, extra["else"], extra["else_sort"])
    column.expr, column.sort_by = label_expr, sort_name
    if sort_name not in taken:
        taken.add(sort_name)
        added.append(Column(sort_name, words["data_types"]["int64"], expr=sort_expr, hidden=True, folder=column.folder))
    return added


def _cycle(table_name: str, name: str, links: dict[str, str | None], errors: specyaml.Errors, parent) -> bool:
    seen, current = [name], links.get(name)
    texts = terms.texts()["table"]
    while current in links:
        if current in seen:
            path = texts["cycle_step"].join([*seen, current])
            errors.add(parent, name, texts["cycle"].format(where=terms.member(table_name, name), path=path))
            return True
        seen.append(current)
        current = links[current]
    return False


def _typed_keys(where: str, extra: dict, key_type: str, declared: bool, errors: specyaml.Errors) -> list[tuple[str, str]] | None:
    mapping = extra["label_map"]
    texts = terms.texts()
    pairs, seen, failed = [], {}, False
    for raw, label in extra["labels"]:
        try:
            literal, typed = declare.key(raw, key_type, blank_allowed=not declared)
        except ValueError as e:
            errors.add(mapping, raw, texts["column"]["prefixed"].format(where=where, message=e))
            failed = True
            continue
        if typed in seen:
            table = texts["table"]
            same = table["codes_case"] if key_type == terms.storage()["data_types"]["string"] else table["codes_same"].format(type=key_type)
            errors.add(mapping, raw, table["codes_duplicate"].format(where=where, first=seen[typed], code=raw, same=same))
            failed = True
            continue
        seen[typed] = raw
        pairs.append((literal, label))
    return None if failed else pairs
