from .... import config
from ... import specyaml
from .. import declare, policy
from ..semantic import RefreshPolicy, Table
from . import terms


def _keys() -> dict:
    return terms.keys()[policy.KEY]


def _text(key: str, **values) -> str:
    return terms.texts()[policy.KEY][key].format(**values)


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parsed_policy(table_name: str, spec: dict, declared: bool, context: dict) -> RefreshPolicy | None:
    keys = _keys()
    if keys["key"] not in spec:
        return None
    errors: specyaml.Errors = context["errors"]
    found = len(errors.messages)
    value = spec[keys["key"]]
    if not isinstance(value, dict):
        errors.add(spec, keys["key"], _text("mapping", table=table_name))
        return None
    for message in specyaml.unknown_keys(value, {keys[k] for k in ("rolling", "incremental", "filter", "polling", "hybrid")}):
        errors.add(spec, keys["key"], _text("prefixed", table=table_name, message=message))
    rolling = _window(table_name, value, keys["rolling"], False, errors)
    incremental = _window(table_name, value, keys["incremental"], True, errors)
    column = value.get(keys["filter"])
    if declared and not (isinstance(column, str) and column.strip()):
        errors.add(spec, keys["key"], _text("filter_needed", table=table_name))
    if not declared and keys["filter"] in value:
        errors.add(value, keys["filter"], _text("filter_source_only", table=table_name))
    polling = value.get(keys["polling"])
    if polling is not None and not (isinstance(polling, str) and polling.strip()):
        errors.add(value, keys["polling"], _text("polling", table=table_name))
    hybrid = value.get(keys["hybrid"])
    if hybrid is not None and hybrid is not True:
        errors.add(value, keys["hybrid"], _text("hybrid", table=table_name))
    if not declared and len(policy.refers(str(spec.get(terms.keys()["m"]) or ""))) < len(policy.names()):
        context["warnings"].append(_text("m_unfiltered", table=table_name, names=config.listed(policy.names())))
    if len(errors.messages) > found or rolling is None or incremental is None:
        return None
    return RefreshPolicy(
        rolling[keys["granularity"]],
        rolling[keys["periods"]],
        incremental[keys["granularity"]],
        incremental[keys["periods"]],
        incremental.get(keys["offset"]),
        polling,
        hybrid is True,
        column if declared else None,
    )


def _window(table_name: str, value: dict, part: str, offset: bool, errors: specyaml.Errors) -> dict | None:
    keys = _keys()
    window = value.get(part)
    if not isinstance(window, dict):
        errors.add(value, part, _text("window", table=table_name, part=part))
        return None
    found = len(errors.messages)
    allowed = {keys["granularity"], keys["periods"], *([keys["offset"]] if offset else [])}
    for message in specyaml.unknown_keys(window, allowed):
        errors.add(value, part, _text("prefixed", table=table_name, message=message))
    grains = policy.granularities()
    if window.get(keys["granularity"]) not in grains:
        errors.add(window, keys["granularity"], _text("granularity", table=table_name, part=part, granularities=config.listed(grains)))
    periods = window.get(keys["periods"])
    if not (_whole(periods) and periods > 0):
        errors.add(window, keys["periods"], _text("periods", table=table_name, part=part))
    if offset and keys["offset"] in window and not _whole(window[keys["offset"]]):
        errors.add(window, keys["offset"], _text("offset", table=table_name, part=part))
    return window if len(errors.messages) == found else None


def bounds(table_name: str, spec: dict, given: RefreshPolicy, plain: list[dict], errors: specyaml.Errors) -> tuple[str, str] | None:
    column = next((c for c in plain if c["from"] == given.filter), None)
    found = [declare.bound(name, column) for name in policy.names()]
    reason = next((reason for _, reason in found if reason), None)
    if reason:
        errors.add(spec[_keys()["key"]], _keys()["filter"], _text("unbounded", table=table_name, reason=reason))
        return None
    return found[0][0], found[1][0]


def checked_range(spec: dict, source: dict | None, tables: list[Table], expressions: dict[str, str], errors: specyaml.Errors, warnings: list[str]) -> dict:
    reserved = {n.casefold() for n in policy.names()}
    held = [t for t in tables if t.policy]
    if not held:
        found = [n for n, m in [*expressions.items(), *((t.name, t.m) for t in tables)] if policy.refers(str(m or ""))]
        if found:
            warnings.append(_text("without_policy", names=config.listed(policy.names()), found=config.listed(dict.fromkeys(found))))
        return expressions
    declared = spec.get(terms.keys()["expressions"]) or {}
    for name in declared:
        if str(name).casefold() in reserved:
            errors.add(declared, name, _text("reserved_expression", name=name))
    first = spec[terms.keys()["tables"]][held[0].name]
    for name in (source or {}).get(terms.keys()["expressions"]) or {}:
        if str(name).casefold() in reserved:
            errors.add(first, _keys()["key"], _text("reserved_parameter", name=name))
    return {**expressions, **policy.expressions()}
