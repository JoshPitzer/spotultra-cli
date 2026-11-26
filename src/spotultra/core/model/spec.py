from pathlib import Path

from ... import config, datafiles
from ...errors import SpecError
from .. import mcode, specyaml
from . import declare
from .parsing import member_spec, model_checks, policy_spec, storage_checks, table_spec, terms
from .semantic import Column, Model, Table


def load(path: Path, source: dict | None = None, text: str | None = None, rules: dict | None = None, name: str | None = None) -> tuple[Model, list[str]]:
    model, warnings, messages, _ = parse(path, source, text, rules, name)
    if messages:
        raise SpecError(config.listed(dict.fromkeys(messages)))
    return model, warnings


def parse(
    path: Path, source: dict | None = None, text: str | None = None, rules: dict | None = None, name: str | None = None
) -> tuple[Model, list[str], list[str], dict]:
    texts = terms.texts()
    if not isinstance(rules, dict) or not isinstance(rules.get("model"), dict):
        raise SpecError(texts["model"]["rules_needed"])
    words = rules["model"]
    path = Path(path)
    if text is None and not path.exists():
        raise SpecError(texts["model"]["not_found"].format(path=path))
    keys = terms.keys()
    spec = specyaml.load(path, text) or {}
    if not isinstance(spec, dict) or (keys["name"] not in spec and name is None) or not spec.get(keys["tables"]):
        raise SpecError(texts["model"]["name_tables" if name is None else "tables_needed"].format(path=path))
    errors = specyaml.Errors(path)
    for message in specyaml.unknown_keys(spec, terms.MODEL_KEYS):
        unknown_key = next(k for k in spec if k not in terms.MODEL_KEYS)
        errors.add(spec, unknown_key, texts["model"]["unknown_keys"].format(message=message, keys=terms.listed(sorted(terms.MODEL_KEYS))))
    measures_table = spec.get(keys["measures_table"], str(words["measures_table"]))
    names = list(spec[keys["tables"]]) + ([measures_table] if spec.get(keys["measures"]) else [])
    warnings: list[str] = []
    culture = str(specyaml.raw(spec, keys["culture"]) or words["culture"])
    context = {"names": names, "warnings": warnings, "errors": errors, "culture": culture, "source": source, "row_level": [], "rules": rules}
    tables = [table for n, s in spec[keys["tables"]].items() if (table := table_spec.parsed_table(n, s, context, spec[keys["tables"]]))]
    row_level = [where for where in context["row_level"] if not model_checks.builds_on_dax_columns(where, tables, names)]
    if row_level:
        warnings.append(texts["model"]["row_level"].format(columns=config.listed(row_level)))
    lake = _lake(tables)
    named = keys["measures_table"] in spec and specyaml.raw(spec, keys["measures_table"]) in spec[keys["tables"]]
    if spec.get(keys["measures"]) and (lake or named):
        _owned(spec, tables, names, warnings, errors, lake)
    elif spec.get(keys["measures"]):
        _measures_table(spec, keys, texts, words, names, warnings, errors, tables, measures_table)
    name = _comparisons(spec, keys, texts, rules, tables, errors, measures_table, name)
    return _built_model(path, spec, source, name, keys, rules, tables, errors, warnings, culture, measures_table)


def _measures_table(spec, keys, texts, words, names, warnings, errors, tables, measures_table) -> None:
    listed = spec[keys["measures"]]
    measures = [m for i, s in enumerate(listed) if (m := member_spec.parsed_measure(s, names, warnings, errors, listed, i))]
    if measures_table in {t.name for t in tables}:
        errors.add(spec, keys["measures"], texts["model"]["measures_is_table"].format(name=measures_table, key=keys["measures_table"]))
    shape = config.data(*datafiles.LANGUAGES_M)["measures_table"]
    column = Column(shape["column"], hidden=True)
    tables.append(Table(measures_table, shape["m"].format(column=shape["column"]), [column], measures, desc=str(words["measures_description"])))


def _comparisons(spec, keys, texts, rules, tables, errors, measures_table, name) -> str | None:
    if spec.get(keys["compare"]):
        compare, prior, told = keys["compare"], keys["prior_year"], texts["compare"]
        unknown = specyaml.unknown_keys(spec[compare], {prior}) if isinstance(spec[compare], dict) else [told["mapping"]]
        for message in unknown:
            errors.add(spec, compare, told["prefixed"].format(message=message))
        known = {m.name for t in tables for m in t.measures}
        for name in (spec[compare].get(prior) or []) if isinstance(spec[compare], dict) else []:
            if str(name) not in known:
                errors.add(spec, compare, told["unknown_measure"].format(name=name))
        date_table, date_column = str(rules["draft"]["date_table"]), str(rules["draft"]["date_column"])
        if date_table not in {t.name for t in tables}:
            errors.add(spec, compare, told["calendar"].format(table=date_table, column=date_column))
        for table in tables:
            if table.name == measures_table and isinstance(spec[compare], dict):
                table.measures += declare.comparisons(table.measures, spec[compare], rules)
    return name


def _built_model(path, spec, source, name, keys, rules, tables, errors, warnings, culture, measures_table) -> tuple[Model, list[str], list[str], dict]:
    for table in tables:
        table.measures += declare.companions(table.measures, rules)
    given = spec.get(keys["relationships"]) or []
    relationships = [r for i, text in enumerate(given) if (r := member_spec.parsed_relationship(text, errors, spec[keys["relationships"]], i))]
    expressions = policy_spec.checked_range(spec, source, tables, _expressions(spec, source, warnings), errors, warnings)
    written = str(specyaml.raw(spec, keys["name"])) if keys["name"] in spec else name
    model = Model(written, tables, expressions, relationships, culture)
    parsed = not errors.messages
    model_checks.check_names(model, spec, measures_table, errors)
    if parsed:
        model_checks.check_model(model, spec, measures_table, errors)
        storage_checks.check(model, spec, errors, warnings)
    return model, warnings, errors.messages, _locations(path, spec)


def _locations(path: Path, spec: dict) -> dict:
    keys = terms.keys()
    columns, measures, name = keys["columns"], keys["measures"], keys["name"]
    found = {}
    for table_name, t in spec[keys["tables"]].items():
        if not isinstance(t, dict):
            continue
        if keys["dax"] in t:
            found[("table", table_name)] = specyaml.where(path, t, keys["dax"])
        for column_name in t.get(columns) or {}:
            found[(table_name, column_name)] = specyaml.where(path, t[columns], column_name)
        for i, m in enumerate(t.get(measures) or []):
            if isinstance(m, dict) and name in m:
                found[("measure", specyaml.raw(m, name))] = specyaml.where(path, t[measures], i)
    for i, m in enumerate(spec.get(measures) or []):
        if isinstance(m, dict) and name in m:
            found[("measure", specyaml.raw(m, name))] = specyaml.where(path, spec[measures], i)
    return found


def _lake(tables: list[Table]) -> str | None:
    modes = terms.storage()["modes"]
    held = {modes[k] for k in terms.keys()["no_measures_table"]}
    return next((t.mode for t in tables if t.mode in held), None)


def _owned(spec: dict, tables: list[Table], names: list[str], warnings: list[str], errors: specyaml.Errors, mode: str | None) -> None:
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
    keys = terms.keys()
    expressions = dict(spec.get(keys["expressions"]) or {})
    injected = (source or {}).get("expressions") or {}
    groups = (source or {}).get("groups") or {terms.source_name(): list(injected)}
    first = ((source or {}).get("names") or [None])[0]
    tables = [t for t in spec[keys["tables"]].values() if isinstance(t, dict)]
    added: dict[str, str] = {}
    for name, members in groups.items():
        if not injected or not any(_reads(t, name, first) for t in tables):
            continue
        if name in expressions:
            if str(expressions[name]).strip() != str(injected.get(name, "")).strip():
                warnings.append(terms.texts()["model"]["own_source"].format(source=name))
            continue
        added.update({k: injected[k] for k in members})
    return {**added, **expressions} if added else expressions


def _reads(table: dict, name: str, first: str | None) -> bool:
    keys = terms.keys()
    if keys["source"] in table:
        chosen = specyaml.raw(table, keys["from_source"]) if keys["from_source"] in table else None
        return terms.source_name(None if chosen == first else chosen) == name
    return name in mcode.references(str(table.get(keys["m"]) or "")) or terms.reads_source(table, name)
