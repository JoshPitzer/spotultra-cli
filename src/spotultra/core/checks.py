import re
from pathlib import Path

from .. import config
from ..errors import SpecError
from . import dax, specyaml

_KEYS = {"name", "dax", "expect", "tolerance", "relative", "by", "column", "in", "between", "blank", "source", "where"}
SOURCES = ("documentation", "structural", "requirement")
BUDGET = 60
SOURCE_HELP = (
    "documentation = a control total the source documents state, structural = a fact about the data shape, "
    "requirement = a value the business requirement decides"
)
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_FIELD = re.compile(r"^\s*(?:'((?:[^']|'')+)'|([^\[\]']+?))\s*\[([^\[\]]+)\]\s*$")
_SHOWN = 10
MESSAGES_PATH = ("messages", "core", "core.yaml")
RESULT_PATH = ("exchange", "layout.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")


def load(path: Path) -> list[dict]:
    checks, messages = parse(path)
    if messages:
        raise SpecError(config.listed(dict.fromkeys(messages)))
    return checks


def parse(path: Path) -> tuple[list, list[str]]:
    checks = specyaml.load(Path(path)) or []
    if not isinstance(checks, list):
        raise SpecError(f"{path}: a list of checks, each with name and dax (a scalar DAX expression)")
    errors = specyaml.Errors(path)
    for i, c in enumerate(checks):
        if not isinstance(c, dict) or "name" not in c or ("dax" not in c and "column" not in c):
            errors.add(checks, i, "each check needs name and dax (a scalar DAX expression), or name and column with in: or between:")
            continue
        c["name"] = specyaml.raw(c, "name")
        source = specyaml.raw(c, "source") if "source" in c else None
        if source not in SOURCES:
            errors.add(checks, i, f"check '{c['name']}': needs source: one of {', '.join(SOURCES)} ({SOURCE_HELP})")
        for message in _shape(c):
            errors.add(checks, i, f"check '{c['name']}': {message}")
        if "expect" in c and c["expect"] is not None and not isinstance(c["expect"], (dict, list)):
            text = specyaml.raw(c, "expect")
            c["expect"] = text if specyaml.quoted(c, "expect") else _expected(text)
        for message in specyaml.unknown_keys(c, _KEYS):
            errors.add(checks, i, f"check '{c['name']}': {message}")
    return checks, errors.messages


def _shape(c: dict) -> list[str]:
    problems = []
    if "dax" in c and "column" in c:
        problems.append("use either dax or column, not both")
    if "column" in c:
        if field(str(c["column"])) is None:
            problems.append("column must be Table[Column]")
        if ("in" in c) == ("between" in c):
            problems.append("a column check needs in: [values] or between: [low, high]")
        if "in" in c and (not isinstance(c["in"], list) or not c["in"]):
            problems.append("in: must be a non-empty list of values")
        if "between" in c and (not isinstance(c["between"], list) or len(c["between"]) != 2):
            problems.append("between: must be [low, high]")
        if {"expect", "tolerance", "relative", "by"} & set(c):
            problems.append("expect, tolerance, relative and by apply to dax checks")
        if "blank" in c and ("in" not in c or not isinstance(c["blank"], bool)):
            problems.append("blank: true (allow BLANK) applies to column checks with in:")
    else:
        if "blank" in c:
            problems.append("blank: applies to column checks with in:")
        if "in" in c and (not isinstance(c["in"], list) or not c["in"]):
            problems.append("in: must be a non-empty list of values")
        if "between" in c and (not isinstance(c["between"], list) or len(c["between"]) != 2):
            problems.append("between: must be [low, high]")
        if "by" in c and ({"in", "between"} & set(c)):
            problems.append("in: and between: apply to scalar dax checks, not with by:")
    if "by" in c and field(str(c["by"])) is None:
        problems.append("by must be Table[Column]")
    return problems


def field(text: str) -> tuple[str, str] | None:
    m = _FIELD.match(text)
    if not m:
        return None
    table = (m.group(1) or "").replace("''", "'") if m.group(1) else m.group(2).strip()
    return table, m.group(3).strip()


def kind(check: dict) -> str:
    if "column" in check:
        return "in" if "in" in check else "between"
    return "by" if "by" in check else "scalar"


def query(check: dict, column_types: dict[tuple[str, str], str] | None = None) -> str:
    if kind(check) == "by":
        table, column = field(str(check["by"]))
        return f'EVALUATE SUMMARIZECOLUMNS({dax.column(table, column)}, "v", {check["dax"]}\n)'
    table, column = field(str(check["column"]))
    ref = dax.column(table, column)
    if kind(check) == "in":
        text = (column_types or {}).get((table.lower(), column.lower()), "string") == "string"
        literals = ", ".join(dax.string(v) if text else _literal(v) for v in check["in"])
        blanks = f"NOT ISBLANK({ref}) && " if check.get("blank") else ""
        return f'EVALUATE FILTER(SUMMARIZECOLUMNS({ref}, "v", COUNTROWS({dax.table(table)})), {blanks}NOT {ref} IN {{{literals}}})'
    return f'EVALUATE ROW("lo", MIN({ref}), "hi", MAX({ref}))'


def _literal(value) -> str:
    text = str(value).strip()
    if isinstance(value, bool) or text.lower() in ("true", "false"):
        return "TRUE()" if text.lower() == "true" else "FALSE()"
    return text if _NUMBER.match(text) else '"' + text.replace('"', '""') + '"'


def evaluate_rows(check: dict, rows: list[dict]) -> dict:
    name = check["name"]
    if kind(check) == "in":
        offenders = [(next((v for k, v in r.items() if k != "v"), None), r.get("v")) for r in rows]
        keys, expect = _result_keys(), _listed("values_in", check[_spec_keys()["in"]])
        if not offenders:
            return {keys["name"]: name, keys["status"]: keys["pass_status"], keys["got"]: 0, keys["expect"]: expect}
        texts = _texts()
        shown = [texts["value_count"].format(value=_show(v), count=n) for v, n in offenders[:_SHOWN]]
        detail = texts["other_values"].format(values=config.listed([*shown, *_more(len(offenders))]))
        return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: len(offenders), keys["expect"]: expect, keys["detail"]: detail}
    if kind(check) == "between":
        low, high = check["between"]
        row = rows[0] if rows else {}
        lo, hi = row.get("lo"), row.get("hi")
        passed = lo is not None and hi is not None and _number(lo) >= _number(low) and _number(hi) <= _number(high)
        result = {"name": name, "status": "pass" if passed else "FAIL", "got": [lo, hi], "expect": [low, high]}
        return result if passed else {**result, "detail": "MIN and MAX of the column" if lo is not None else "got: BLANK"}
    expected = check.get("expect", "nonblank")
    per_group = {**check, "expect": None if expected == "nonblank" else expected}
    failed = []
    for r in rows:
        group = next((v for k, v in r.items() if k != "v"), None)
        got = r.get("v")
        ok = got is not None if expected == "nonblank" else evaluate(per_group, got)["status"] == "pass"
        if not ok:
            failed.append((group, got))
    if not rows:
        return {"name": name, "status": "FAIL", "got": 0, "expect": expected, "detail": "no groups"}
    if not failed:
        return {"name": name, "status": "pass", "got": len(rows), "expect": expected, "detail": f"{len(rows)} groups"}
    texts, keys = _texts(), _result_keys()
    shown = [texts["group_value"].format(group=_show(g), value=_show(v)) for g, v in failed[:_SHOWN]]
    detail = texts["failed_groups"].format(failed=len(failed), rows=len(rows), groups=config.listed([*shown, *_more(len(failed))]))
    return {keys["name"]: name, keys["status"]: keys["fail_status"], keys["got"]: len(failed), keys["expect"]: expected, keys["detail"]: detail}


def _listed(template: str, values) -> str:
    return _texts()[template].format(values=config.listed(map(str, values)))


def _more(count: int) -> list[str]:
    return [_texts()["more"].format(count=count - _SHOWN)] if count > _SHOWN else []


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["checks"]


def _result_keys() -> dict:
    return config.data(*RESULT_PATH)["verify"]


def _spec_keys() -> dict:
    return config.data(*SPEC_KEYS_PATH)["checks.yaml"]


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _show(value) -> str:
    return "BLANK" if value is None else str(value)


def _expected(text: str):
    if not _NUMBER.match(text.strip()):
        return text
    value = float(text)
    return int(value) if re.fullmatch(r"[+-]?\d+", text.strip()) else value


def _blank(expected):
    numeric = isinstance(expected, (int, float)) and not isinstance(expected, bool)
    return 0 if numeric or (isinstance(expected, str) and _NUMBER.match(expected.strip())) else ""


def evaluate(check: dict, got) -> dict:
    if "between" in check or "in" in check:
        return _ranged(check, got)
    expected = check.get("expect")
    if isinstance(expected, str) and expected.strip().lower() == "nonblank":
        status = "pass" if got is not None else "FAIL"
        return {"name": check["name"], "status": status, "got": got, "expect": "nonblank", **({} if got is not None else {"detail": "got: BLANK"})}
    tolerance = float(check.get("tolerance", 0))
    blank = got is None and expected is not None
    if blank:
        got = _blank(expected)
    if expected is None:
        passed = True
    elif isinstance(expected, (int, float)) and isinstance(got, (int, float)):
        scale = abs(expected) if check.get("relative") else 1
        passed = abs(got - expected) <= max(tolerance * scale, 1e-9)
    elif isinstance(expected, str) and isinstance(got, (int, float)) and not isinstance(got, bool) and _NUMBER.match(expected.strip()):
        passed = abs(got - float(expected)) <= max(tolerance * (abs(float(expected)) if check.get("relative") else 1), 1e-9)
    elif isinstance(got, bool) and str(expected).lower() in ("true", "false"):
        passed = got == (str(expected).lower() == "true")
    else:
        passed = str(got) == str(expected)
    result = {"name": check["name"], "status": "pass" if passed else "FAIL", "got": None if blank else got, "expect": expected}
    return {**result, "detail": "got: BLANK"} if blank else result


def _ranged(check: dict, got) -> dict:
    name = check["name"]
    texts, keys = _texts(), _result_keys()
    if got is None:
        between = _spec_keys()["between"]
        expect = texts["between"].format(range=list(check[between])) if between in check else _listed("in_values", check[_spec_keys()["in"]])
        return {"name": name, "status": "FAIL", "got": None, "expect": expect, "detail": "got: BLANK"}
    if "between" in check:
        low, high = check["between"]
        passed = _number(low) <= _number(got) <= _number(high)
        status = keys["pass_status"] if passed else keys["fail_status"]
        return {keys["name"]: name, keys["status"]: status, keys["got"]: got, keys["expect"]: texts["between"].format(range=[low, high])}
    allowed = list(check["in"])
    passed = any(str(got) == str(v) or (isinstance(got, (int, float)) and _number(v) == got) for v in allowed)
    status = keys["pass_status"] if passed else keys["fail_status"]
    return {keys["name"]: name, keys["status"]: status, keys["got"]: got, keys["expect"]: _listed("in_values", allowed)}
