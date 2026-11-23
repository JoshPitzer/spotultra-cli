import re
from pathlib import Path

from .. import config
from ..errors import SpecError
from . import dax, specyaml

MESSAGES_PATH = ("messages", "core", "core.yaml")
RESULT_PATH = ("exchange", "layout.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")
LANGUAGE_PATH = ("languages", "dax.yaml")
DEVELOP_MESSAGES_PATH = ("messages", "develop.yaml")
TMDL_PATH = ("formats", "tmdl.yaml")
BUDGET = config.data(*RESULT_PATH)["core_limits"]["check_budget"]


def load(path: Path) -> list[dict]:
    checks, messages = parse(path)
    if messages:
        raise SpecError(config.listed(dict.fromkeys(messages)))
    return checks


def parse(path: Path) -> tuple[list, list[str]]:
    texts, keys = _texts(), _spec_keys()
    name, expect, source = keys["name"], keys["expect"], keys["source"]
    allowed = {keys[k] for k in ("name", "dax", "expect", "tolerance", "relative", "by", "column", "in", "between", "blank", "source", "where")}
    checks = specyaml.load(Path(path)) or []
    if not isinstance(checks, list):
        raise SpecError(texts["not_list"].format(path=path))
    errors = specyaml.Errors(path)
    for i, c in enumerate(checks):
        if not isinstance(c, dict) or name not in c or (keys["dax"] not in c and keys["column"] not in c):
            errors.add(checks, i, texts["needs"])
            continue
        c[name] = specyaml.raw(c, name)
        given = specyaml.raw(c, source) if source in c else None
        if given not in keys["sources"]:
            errors.add(checks, i, texts["needs_source"].format(name=c[name], sources=", ".join(keys["sources"]), help=texts["source_help"]))
        for message in _shape(c):
            errors.add(checks, i, texts["prefixed"].format(name=c[name], message=message))
        if expect in c and c[expect] is not None and not isinstance(c[expect], (dict, list)):
            text = specyaml.raw(c, expect)
            c[expect] = text if specyaml.quoted(c, expect) else _expected(text)
        for message in specyaml.unknown_keys(c, allowed):
            errors.add(checks, i, texts["prefixed"].format(name=c[name], message=message))
    return checks, errors.messages


def _shape(c: dict) -> list[str]:
    texts, keys = _texts(), _spec_keys()
    column, values, between, by, blank = keys["column"], keys["in"], keys["between"], keys["by"], keys["blank"]
    problems = []
    if keys["dax"] in c and column in c:
        problems.append(texts["dax_or_column"])
    if column in c:
        if field(str(c[column])) is None:
            problems.append(texts["column_field"])
        if (values in c) == (between in c):
            problems.append(texts["column_range"])
        if values in c and (not isinstance(c[values], list) or not c[values]):
            problems.append(texts["in_list"])
        if between in c and (not isinstance(c[between], list) or len(c[between]) != 2):
            problems.append(texts["between_pair"])
        if {keys["expect"], keys["tolerance"], keys["relative"], by} & set(c):
            problems.append(texts["dax_only"])
        if blank in c and (values not in c or not isinstance(c[blank], bool)):
            problems.append(texts["blank_in"])
    else:
        if blank in c:
            problems.append(texts["blank_column"])
        if values in c and (not isinstance(c[values], list) or not c[values]):
            problems.append(texts["in_list"])
        if between in c and (not isinstance(c[between], list) or len(c[between]) != 2):
            problems.append(texts["between_pair"])
        if by in c and ({values, between} & set(c)):
            problems.append(texts["scalar_only"])
    if by in c and field(str(c[by])) is None:
        problems.append(texts["by_field"])
    return problems


def field(text: str) -> tuple[str, str] | None:
    m = re.compile(_forms()["field"]).match(text)
    if not m:
        return None
    syntax = config.data(*LANGUAGE_PATH)["syntax"]
    table = (m.group(1) or "").replace(syntax["quoted_escaped"], syntax["quoted"]) if m.group(1) else m.group(2).strip()
    return table, m.group(3).strip()


def kind(check: dict) -> str:
    keys = _spec_keys()
    if keys["column"] in check:
        return keys["in"] if keys["in"] in check else keys["between"]
    return keys["by"] if keys["by"] in check else keys["scalar_kind"]


def query(check: dict, column_types: dict[tuple[str, str], str] | None = None) -> str:
    keys, forms, alias = _spec_keys(), _forms(), _alias()
    if kind(check) == keys["by"]:
        table, column = field(str(check[keys["by"]]))
        return forms["by_query"].format(column=dax.column(table, column), alias=alias, expression=check[keys["dax"]])
    table, column = field(str(check[keys["column"]]))
    ref = dax.column(table, column)
    if kind(check) == keys["in"]:
        string = config.data(*TMDL_PATH)["data_types"]["string"]
        text = (column_types or {}).get((table.lower(), column.lower()), string) == string
        separator = config.data(*LANGUAGE_PATH)["visual_queries"]["separator"]
        literals = separator.join(dax.string(v) if text else _literal(v) for v in check[keys["in"]])
        blanks = forms["not_blank"].format(column=ref) if check.get(keys["blank"]) else ""
        return forms["in_query"].format(column=ref, alias=alias, table=dax.table(table), blanks=blanks, literals=literals)
    return forms["between_query"].format(low=forms["low"], high=forms["high"], column=ref)


def _literal(value) -> str:
    text = str(value).strip()
    if isinstance(value, bool) or text.lower() in ("true", "false"):
        return config.data(*LANGUAGE_PATH)["visual_queries"]["boolean"].format(value=text.upper())
    return text if _numeric().match(text) else dax.string(text)


def evaluate_rows(check: dict, rows: list[dict]) -> dict:
    spec, keys, alias = _spec_keys(), _result_keys(), _alias()
    name = check[spec["name"]]
    if kind(check) == spec["in"]:
        offenders = [(next((v for k, v in r.items() if k != alias), None), r.get(alias)) for r in rows]
        expect = _listed("values_in", check[spec["in"]])
        if not offenders:
            return {keys["name"]: name, keys["status"]: keys["pass_status"], keys["got"]: 0, keys["expect"]: expect}
        texts = _texts()
        shown = [texts["value_count"].format(value=_show(v), count=n) for v, n in offenders[: _shown()]]
        detail = texts["other_values"].format(values=config.listed([*shown, *_more(len(offenders))]))
        return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: len(offenders), keys["expect"]: expect, keys["detail"]: detail}
    if kind(check) == spec["between"]:
        low, high = check[spec["between"]]
        row = rows[0] if rows else {}
        forms = _forms()
        lo, hi = row.get(forms["low"]), row.get(forms["high"])
        passed = lo is not None and hi is not None and _number(lo) >= _number(low) and _number(hi) <= _number(high)
        status = keys["pass_status"] if passed else keys["fail_status"]
        result = {keys["name"]: name, keys["status"]: status, keys["got"]: [lo, hi], keys["expect"]: [low, high]}
        return result if passed else {**result, keys["detail"]: _texts()["min_max"] if lo is not None else _texts()["got_blank"]}
    nonblank = spec["nonblank"]
    expected = check.get(spec["expect"], nonblank)
    per_group = {**check, spec["expect"]: None if expected == nonblank else expected}
    failed = []
    for r in rows:
        group = next((v for k, v in r.items() if k != alias), None)
        got = r.get(alias)
        ok = got is not None if expected == nonblank else evaluate(per_group, got)[keys["status"]] == keys["pass_status"]
        if not ok:
            failed.append((group, got))
    texts = _texts()
    if not rows:
        return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: 0, keys["expect"]: expected, keys["detail"]: texts["no_groups"]}
    if not failed:
        detail = texts["groups"].format(count=len(rows))
        return {keys["name"]: name, keys["status"]: keys["pass_status"], keys["got"]: len(rows), keys["expect"]: expected, keys["detail"]: detail}
    shown = [texts["group_value"].format(group=_show(g), value=_show(v)) for g, v in failed[: _shown()]]
    detail = texts["failed_groups"].format(failed=len(failed), rows=len(rows), groups=config.listed([*shown, *_more(len(failed))]))
    return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: len(failed), keys["expect"]: expected, keys["detail"]: detail}


def _listed(template: str, values) -> str:
    return _texts()[template].format(values=config.listed(map(str, values)))


def _more(count: int) -> list[str]:
    shown = _shown()
    return [_texts()["more"].format(count=count - shown)] if count > shown else []


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["checks"]


def _result_keys() -> dict:
    return config.data(*RESULT_PATH)["verify"]


def _spec_keys() -> dict:
    return config.data(*SPEC_KEYS_PATH)["checks.yaml"]


def _forms() -> dict:
    return config.data(*LANGUAGE_PATH)["checks"]


def _alias() -> str:
    return config.data(*RESULT_PATH)["dax"]["single_alias"]


def _limits() -> dict:
    return config.data(*RESULT_PATH)["core_limits"]


def _shown() -> int:
    return _limits()["check_shown"]


def _numeric() -> re.Pattern:
    return re.compile(_forms()["number"])


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _show(value) -> str:
    return config.data(*DEVELOP_MESSAGES_PATH)["verify"]["blank"] if value is None else str(value)


def _expected(text: str):
    if not _numeric().match(text.strip()):
        return text
    value = float(text)
    return int(value) if re.fullmatch(_forms()["integer"], text.strip()) else value


def _blank(expected):
    numeric = isinstance(expected, (int, float)) and not isinstance(expected, bool)
    return 0 if numeric or (isinstance(expected, str) and _numeric().match(expected.strip())) else ""


def evaluate(check: dict, got) -> dict:
    spec, keys, texts = _spec_keys(), _result_keys(), _texts()
    if spec["between"] in check or spec["in"] in check:
        return _ranged(check, got)
    expected = check.get(spec["expect"])
    nonblank = spec["nonblank"]
    if isinstance(expected, str) and expected.strip().lower() == nonblank:
        status = keys["pass_status"] if got is not None else keys["fail_status"]
        blank_detail = {} if got is not None else {keys["detail"]: texts["got_blank"]}
        return {keys["name"]: check[spec["name"]], keys["status"]: status, keys["got"]: got, keys["expect"]: nonblank, **blank_detail}
    tolerance = float(check.get(spec["tolerance"], 0))
    floor = _limits()["check_tolerance"]
    blank = got is None and expected is not None
    if blank:
        got = _blank(expected)
    if expected is None:
        passed = True
    elif isinstance(expected, (int, float)) and isinstance(got, (int, float)):
        scale = abs(expected) if check.get(spec["relative"]) else 1
        passed = abs(got - expected) <= max(tolerance * scale, floor)
    elif isinstance(expected, str) and isinstance(got, (int, float)) and not isinstance(got, bool) and _numeric().match(expected.strip()):
        passed = abs(got - float(expected)) <= max(tolerance * (abs(float(expected)) if check.get(spec["relative"]) else 1), floor)
    elif isinstance(got, bool) and str(expected).lower() in ("true", "false"):
        passed = got == (str(expected).lower() == "true")
    else:
        passed = str(got) == str(expected)
    status = keys["pass_status"] if passed else keys["fail_status"]
    result = {keys["name"]: check[spec["name"]], keys["status"]: status, keys["got"]: None if blank else got, keys["expect"]: expected}
    return {**result, keys["detail"]: texts["got_blank"]} if blank else result


def _ranged(check: dict, got) -> dict:
    spec, texts, keys = _spec_keys(), _texts(), _result_keys()
    name = check[spec["name"]]
    if got is None:
        between = spec["between"]
        expect = texts["between"].format(range=list(check[between])) if between in check else _listed("in_values", check[spec["in"]])
        return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: None, keys["expect"]: expect, keys["detail"]: texts["got_blank"]}
    if spec["between"] in check:
        low, high = check[spec["between"]]
        passed = _number(low) <= _number(got) <= _number(high)
        status = keys["pass_status"] if passed else keys["fail_status"]
        return {keys["name"]: name, keys["status"]: status, keys["got"]: got, keys["expect"]: texts["between"].format(range=[low, high])}
    allowed = list(check[spec["in"]])
    passed = any(str(got) == str(v) or (isinstance(got, (int, float)) and _number(v) == got) for v in allowed)
    status = keys["pass_status"] if passed else keys["fail_status"]
    return {keys["name"]: name, keys["status"]: status, keys["got"]: got, keys["expect"]: _listed("in_values", allowed)}
