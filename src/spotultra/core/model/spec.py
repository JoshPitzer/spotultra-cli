from pathlib import Path

from ...errors import SpecError
from .. import specyaml
from . import declare
from .parsing import member_spec, model_checks, policy_spec, storage_checks, table_spec, terms
from .semantic import Column, Model, Table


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
    for message in specyaml.unknown_keys(spec, terms.MODEL_KEYS):
        errors.add(spec, next(k for k in spec if k not in terms.MODEL_KEYS), f"model: {message}; model keys: {', '.join(sorted(terms.MODEL_KEYS))}")
    measures_table = spec.get("measures_table", str(words["measures_table"]))
    names = list(spec["tables"]) + ([measures_table] if spec.get("measures") else [])
    warnings: list[str] = []
    culture = str(specyaml.raw(spec, "culture") or words["culture"])
    context = {"names": names, "warnings": warnings, "errors": errors, "culture": culture, "source": source, "row_level": [], "rules": rules}
    tables = [table for n, s in spec["tables"].items() if (table := table_spec.parsed_table(n, s, context, spec["tables"]))]
    row_level = [where for where in context["row_level"] if not model_checks.builds_on_dax_columns(where, tables, names)]
    if row_level:
        warnings.append(
            "calculated columns that use only their own row; derive them in Power Query (a column `m:` in a `source:` table, a step in an `m:` table) "
            "so they are computed at refresh and any error is reported: " + ", ".join(row_level)
        )
    keys = terms.keys()
    lake = _lake(tables)
    if spec.get(keys["measures"]) and lake:
        _owned(spec, tables, names, warnings, errors, lake)
    elif spec.get(keys["measures"]):
        measures = [m for i, s in enumerate(spec["measures"]) if (m := member_spec.parsed_measure(s, names, warnings, errors, spec["measures"], i))]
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
    relationships = [
        r for i, text in enumerate(spec.get("relationships") or []) if (r := member_spec.parsed_relationship(text, errors, spec["relationships"], i))
    ]
    expressions = policy_spec.checked_range(spec, source, tables, _expressions(spec, source, warnings), errors, warnings)
    model = Model(str(specyaml.raw(spec, "name")), tables, expressions, relationships, culture)
    if not errors.messages:
        model_checks.check_model(model, spec, measures_table, errors)
        storage_checks.check(model, spec, errors, warnings)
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


def _lake(tables: list[Table]) -> str | None:
    modes = terms.storage()["modes"]
    held = {modes[k] for k in terms.keys()["no_measures_table"]}
    return next((t.mode for t in tables if t.mode in held), None)


def _owned(spec: dict, tables: list[Table], names: list[str], warnings: list[str], errors: specyaml.Errors, mode: str) -> None:
    keys, texts = terms.keys(), terms.texts()["model"]
    listed = spec[keys["measures"]]
    measures = [m for i, s in enumerate(listed) if (m := member_spec.parsed_measure(s, names, warnings, errors, listed, i))]
    named = specyaml.raw(spec, keys["measures_table"])
    owner = next((t for t in tables if t.name == named), None)
    if named is None:
        errors.add(spec, keys["measures"], texts["measures_table_needed"].format(mode=mode))
    elif named not in spec[keys["tables"]]:
        errors.add(spec, keys["measures_table"], texts["measures_table_unknown"].format(name=named, mode=mode))
    elif owner is not None:
        owner.measures += measures


def _expressions(spec: dict, source: dict | None, warnings: list[str]) -> dict[str, str]:
    expressions = dict(spec.get("expressions") or {})
    injected = (source or {}).get("expressions") or {}
    keys = terms.keys()
    uses = any(isinstance(t, dict) and (keys["source"] in t or terms.reads_m_source(t.get(keys["m"]))) for t in spec[keys["tables"]].values())
    uses = uses or any(terms.reads_source(t) for t in spec[keys["tables"]].values())
    if not injected or not uses:
        return expressions
    if "Source" in expressions:
        if str(expressions["Source"]).strip() != str(injected.get("Source", "")).strip():
            warnings.append("model.yaml defines its own Source expression, so spotultra.yaml's source is not injected")
        return expressions
    return {**injected, **expressions}
