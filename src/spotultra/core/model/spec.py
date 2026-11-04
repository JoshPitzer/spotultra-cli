import re
from pathlib import Path

from ...errors import SpecError, SpotUltraError
from .. import dax, specyaml
from . import declare
from .semantic import Column, Measure, Model, Relationship, Table

TYPES = {
    "string": "string",
    "text": "string",
    "int64": "int64",
    "int": "int64",
    "integer": "int64",
    "double": "double",
    "number": "double",
    "decimal": "decimal",
    "currency": "decimal",
    "datetime": "dateTime",
    "date": "dateTime",
    "boolean": "boolean",
    "bool": "boolean",
}
RELATIONSHIP = re.compile(r"^\s*(.+?)\[(.+?)\]\s*(->|<->)\s*(.+?)\[(.+?)\]\s*(inactive)?\s*$")
COLUMN_KEYS = {
    "type",
    "expr",
    "format",
    "hidden",
    "folder",
    "category",
    "summarize",
    "sort_by",
    "desc",
    "from",
    "m",
    "culture",
    "strict",
    "labels",
    "else",
    "else_sort",
}
_COLUMN_FIELDS = {"type", "expr", "format", "hidden", "folder", "category", "summarize", "sort_by", "desc"}
_SOURCE_ONLY = {"culture", "strict", "m"}
_MODEL_FUNCTIONS = {
    "related",
    "relatedtable",
    "lookupvalue",
    "calculate",
    "calculatetable",
    "earlier",
    "earliest",
    "all",
    "allexcept",
    "allselected",
    "filter",
    "values",
    "distinct",
    "countrows",
    "sumx",
    "countx",
    "maxx",
    "minx",
    "averagex",
    "productx",
    "concatenatex",
    "rankx",
    "topn",
    "summarize",
    "summarizecolumns",
    "addcolumns",
    "selectcolumns",
    "treatas",
    "userelationship",
    "crossfilter",
    "path",
    "pathitem",
    "pathlength",
    "pathcontains",
    "sum",
    "count",
    "counta",
    "min",
    "max",
    "average",
    "distinctcount",
    "generate",
    "crossjoin",
    "union",
    "except",
    "intersect",
    "naturalinnerjoin",
    "naturalleftouterjoin",
    "selectedvalue",
    "hasonevalue",
    "isfiltered",
    "iscrossfiltered",
    "isinscope",
    "now",
    "today",
    "utcnow",
    "utctoday",
    "rand",
    "userprincipalname",
    "username",
}
_KINDS = {"string": "string", "text": "string", "int64": "int64", "int": "int64", "integer": "int64", "double": "double", "number": "double"}
_KINDS |= {"decimal": "decimal", "currency": "decimal", "datetime": "datetime", "date": "date", "boolean": "boolean", "bool": "boolean"}
_USES_SOURCE = re.compile(r"\bSource\b")
MEASURE_KEYS = {"name", "expr", "format", "folder", "hidden", "desc"}
TABLE_KEYS = {"m", "source", "columns", "measures", "hidden", "desc"}
MODEL_KEYS = {"name", "culture", "expressions", "tables", "measures", "relationships", "measures_table", "compare"}


def load(path: Path, source: dict | None = None, text: str | None = None, rules: dict | None = None) -> tuple[Model, list[str]]:
    model, warnings, messages, _ = parse(path, source, text, rules)
    if messages:
        raise SpecError("\n".join(dict.fromkeys(messages)))
    return model, warnings


def parse(path: Path, source: dict | None = None, text: str | None = None, rules: dict | None = None) -> tuple[Model, list[str], list[str], dict]:
    if not isinstance(rules, dict) or not isinstance(rules.get("model"), dict):
        raise SpecError("model.yaml needs the report template's rules.yaml with its `model` section (the catalog's _settings/report-templates)")
    words = rules["model"]
    path = Path(path)
    if text is None and not path.exists():
        raise SpecError(f"{path} not found: write model.yaml (name, tables, measures, relationships; see `spotultra guide`)")
    spec = specyaml.load(path, text) or {}
    if not isinstance(spec, dict) or "name" not in spec or not spec.get("tables"):
        raise SpecError(f"{path}: needs `name` and `tables`")
    errors = specyaml.Errors(path)
    for message in specyaml.unknown_keys(spec, MODEL_KEYS):
        errors.add(spec, next(k for k in spec if k not in MODEL_KEYS), f"model: {message}; model keys: {', '.join(sorted(MODEL_KEYS))}")
    measures_table = spec.get("measures_table", str(words["measures_table"]))
    names = list(spec["tables"]) + ([measures_table] if spec.get("measures") else [])
    warnings: list[str] = []
    culture = str(specyaml.raw(spec, "culture") or words["culture"])
    context = {"names": names, "warnings": warnings, "errors": errors, "culture": culture, "source": source, "row_level": [], "rules": rules}
    tables = [table for n, s in spec["tables"].items() if (table := _table(n, s, context, spec["tables"]))]
    row_level = [where for where in context["row_level"] if not _builds_on_dax_columns(where, tables, names)]
    if row_level:
        warnings.append(
            "calculated columns that use only their own row; derive them in Power Query (a column `m:` in a `source:` table, a step in an `m:` table) "
            "so they are computed at refresh and any error is reported: " + ", ".join(row_level)
        )
    if spec.get("measures"):
        measures = [m for i, s in enumerate(spec["measures"]) if (m := _measure(s, names, warnings, errors, spec["measures"], i))]
        if measures_table in {t.name for t in tables}:
            errors.add(spec, "measures", f"measures: the measures table '{measures_table}' is also a table of the model; set measures_table to another name")
        tables.append(Table(measures_table, "#table(type table [x = text], {})", [Column("x", hidden=True)], measures, desc=str(words["measures_description"])))
    if spec.get("compare"):
        unknown = specyaml.unknown_keys(spec["compare"], {"prior_year"}) if isinstance(spec["compare"], dict) else ["compare: a mapping with prior_year"]
        for message in unknown:
            errors.add(spec, "compare", f"compare: {message}; keys: prior_year (a list of measures)")
        known = {m.name for t in tables for m in t.measures}
        for name in (spec["compare"].get("prior_year") or []) if isinstance(spec["compare"], dict) else []:
            if str(name) not in known:
                errors.add(spec, "compare", f"compare: unknown measure '{name}'")
        date_table, date_column = str(rules["draft"]["date_table"]), str(rules["draft"]["date_column"])
        if date_table not in {t.name for t in tables}:
            errors.add(spec, "compare", f"compare: needs a {date_table} table with a {date_column} column (the draft's calendar)")
        for table in tables:
            if table.name == measures_table and isinstance(spec["compare"], dict):
                table.measures += declare.comparisons(table.measures, spec["compare"], rules)
    for table in tables:
        table.measures += declare.companions(table.measures, rules)
    relationships = [r for i, text in enumerate(spec.get("relationships") or []) if (r := _relationship(text, errors, spec["relationships"], i))]
    model = Model(str(specyaml.raw(spec, "name")), tables, _expressions(spec, source, warnings), relationships, culture)
    if not errors.messages:
        _validate(model, spec, measures_table, errors)
    return model, warnings, errors.messages, _locations(path, spec)


def _locations(path: Path, spec: dict) -> dict:
    found = {}
    for table_name, t in spec["tables"].items():
        if not isinstance(t, dict):
            continue
        for column_name in t.get("columns") or {}:
            found[(table_name, column_name)] = specyaml.where(path, t["columns"], column_name)
        for i, m in enumerate(t.get("measures") or []):
            if isinstance(m, dict) and "name" in m:
                found[("measure", specyaml.raw(m, "name"))] = specyaml.where(path, t["measures"], i)
    for i, m in enumerate(spec.get("measures") or []):
        if isinstance(m, dict) and "name" in m:
            found[("measure", specyaml.raw(m, "name"))] = specyaml.where(path, spec["measures"], i)
    return found


def _expressions(spec: dict, source: dict | None, warnings: list[str]) -> dict[str, str]:
    expressions = dict(spec.get("expressions") or {})
    injected = (source or {}).get("expressions") or {}
    uses = any(isinstance(t, dict) and ("source" in t or _USES_SOURCE.search(str(t.get("m") or ""))) for t in spec["tables"].values())
    if not injected or not uses:
        return expressions
    if "Source" in expressions:
        if str(expressions["Source"]).strip() != str(injected.get("Source", "")).strip():
            warnings.append("model.yaml defines its own Source expression, so spotultra.yaml's source is not injected")
        return expressions
    return {**injected, **expressions}


def _table(table_name: str, spec, context: dict, parent) -> Table | None:
    errors: specyaml.Errors = context["errors"]
    if not isinstance(spec, dict) or ("m" not in spec and "source" not in spec):
        errors.add(parent, table_name, f"table {table_name}: needs `m` (Power Query) or `source:` (a table from spotultra.yaml's source)")
        return None
    if "m" in spec and "source" in spec:
        errors.add(parent, table_name, f"table {table_name}: use either `m` or `source:`, not both")
        return None
    for message in specyaml.unknown_keys(spec, TABLE_KEYS):
        errors.add(parent, table_name, f"table {table_name}: {message}")
    declared = "source" in spec
    column_specs = spec.get("columns") or {}
    parsed = [(name, *found) for name, s in column_specs.items() if (found := _column(table_name, name, s, context, column_specs, declared))]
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
    measures = [m for i, s in enumerate(measure_specs) if (m := _measure(s, context["names"], context["warnings"], errors, measure_specs, i))]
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


def _column(table_name: str, column_name: str, spec, context: dict, parent, declared: bool) -> tuple[Column, dict] | None:
    errors: specyaml.Errors = context["errors"]
    if spec is None or isinstance(spec, str):
        words = (spec or "string").split()
        spec = {"type": words[0], "hidden": "hidden" in words[1:]}
    if not isinstance(spec, dict):
        errors.add(parent, column_name, f"{table_name}[{column_name}]: use a type name or a mapping of {sorted(COLUMN_KEYS)}")
        return None
    where = f"{table_name}[{column_name}]"
    reported = len(errors.messages)
    problems = specyaml.unknown_keys(spec, COLUMN_KEYS)
    raw_type = str(spec.get("type", "string")).lower()
    if raw_type not in TYPES:
        problems.append(f"unknown type {raw_type}; use one of {sorted(set(TYPES))}")
    if not declared and set(spec) & _SOURCE_ONLY:
        problems.append(f"{sorted(set(spec) & _SOURCE_ONLY)} apply only in tables with `source:`")
    if not declared and "from" in spec and "labels" not in spec:
        problems.append("`from:` applies only in tables with `source:`, or with `labels:`")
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
    if labels is not None and TYPES.get(raw_type) != "string":
        problems.append("a `labels:` column is a text column; omit `type` or use string")
    else_sort = specyaml.raw(spec, "else_sort") or str(context["rules"]["model"]["else_sort"])
    if else_sort not in ("first", "last"):
        problems.append("`else_sort` must be first or last")
    for message in problems:
        errors.add(parent, column_name, f"{where}: {message}")
    if problems or len(errors.messages) > reported:
        return None
    values = {k: v for k, v in spec.items() if k in _COLUMN_FIELDS}
    values["type"] = TYPES[raw_type]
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
        "kind": _KINDS[raw_type],
        "culture": specyaml.raw(spec, "culture") or context["culture"],
        "parse": parse_format,
        "strict": bool(spec.get("strict")),
        "labels": [(str(k), specyaml.raw(labels, k)) for k in labels] if isinstance(labels, dict) else None,
        "label_map": labels,
        "else": specyaml.raw(spec, "else"),
        "else_sort": else_sort,
    }
    return Column(column_name, **values), extra


def _builds_on_dax_columns(where: str, tables: list[Table], names: list[str]) -> bool:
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


def _row_level(expr: str, table_name: str, names: list[str]) -> bool:
    try:
        found = dax.references(expr, names)
    except SpecError:
        return False
    if any(t.lower() != table_name.lower() for t, _ in found["qualified"]) or found["bare"]:
        return False
    words = {text.lower() for kind, _, text in dax.tokens(expr) if kind == "word"}
    return not (words & _MODEL_FUNCTIONS)


def _measure(spec, names: list[str], warnings: list[str], errors: specyaml.Errors, parent, index: int) -> Measure | None:
    if not isinstance(spec, dict) or "name" not in spec or "expr" not in spec:
        errors.add(parent, index, f"measure {spec}: needs name and expr")
        return None
    unknown = specyaml.unknown_keys(spec, MEASURE_KEYS)
    for message in unknown:
        errors.add(parent, index, f"measure {spec['name']}: {message}")
    if unknown:
        return None
    name = specyaml.raw(spec, "name")
    try:
        expr = dax.quote_tables(str(spec["expr"]), names)
    except SpecError as e:
        errors.add(parent, index, f"measure {name}: {e}")
        return None
    if re.search(r"\+\s*0\s*$", expr.strip()):
        warnings.append(f"measure '{name}' ends with + 0: never blank, so visuals mixing dimension tables cross-join")
    return Measure(**{**spec, "name": name, "expr": expr})


def _relationship(text, errors: specyaml.Errors, parent, index: int) -> Relationship | None:
    match = RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        errors.add(parent, index, f"relationship '{text}': use 'Many[Column] -> One[Column]', '<->' for both directions, ' inactive' suffix")
        return None
    a, ac, arrow, b, bc, inactive = match.groups()
    return Relationship(_unquoted(a), ac, _unquoted(b), bc, active=not inactive, both_directions=arrow == "<->")


def _unquoted(table: str) -> str:
    table = table.strip()
    return table[1:-1].replace("''", "'") if len(table) > 1 and table[0] == table[-1] == "'" else table


def _validate(model: Model, spec: dict, measures_table: str, errors: specyaml.Errors) -> None:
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
