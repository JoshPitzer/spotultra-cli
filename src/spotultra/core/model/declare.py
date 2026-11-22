import math
import re
from decimal import Decimal

from ... import config
from ...errors import SpecError
from .. import dax, mcode
from .semantic import Measure

M_TYPES = {
    "string": "type text",
    "int64": "Int64.Type",
    "double": "type number",
    "decimal": "Currency.Type",
    "date": "type date",
    "datetime": "type datetime",
    "boolean": "type logical",
}
_TIME_PART = re.compile(r"[Hhms]")
_ZERO_VARIABLE = "_v"
_ZERO_DISPLAY = re.compile(r"^\s*VAR\s+(_\w*)\s*=\s*\[((?:[^\]]|\]\])+)\]\s+RETURN\s+IF\s*\(\s*ISBLANK\s*\(\s*\1\s*\)\s*,\s*0\s*,\s*\1\s*\)\s*$", re.I | re.S)
_TRUE = {"true", "yes", "y", "1", "t"}
_FALSE = {"false", "no", "n", "0", "f"}
LANGUAGE = ("languages", "m.yaml")


def m_text(value: str) -> str:
    return mcode.text(value)


def converter(kind: str, culture: str, fmt: str) -> str:
    words = config.data(*LANGUAGE)["converter"]
    shape = words["kinds"][kind]
    options = words["options"].format(format=m_text(fmt), culture=m_text(culture))
    if words["zone_specifier"] in fmt:
        parsed = words["zoned"]
    elif "untimed" in shape and not _TIME_PART.search(fmt):
        parsed = shape["untimed"]
    else:
        parsed = words["timed"]
    moment = words["moment"].format(parsed=parsed.format(options=options))
    return words["function"].format(body=shape["body"].format(moment=moment))


def bound(parameter: str, column: dict | None) -> tuple[str | None, str | None]:
    language = config.data(*LANGUAGE)
    words = language["bound"]
    if column is None:
        return _refused(words, "unread", parameter=parameter)
    kind, fmt = column["kind"], column.get("format")
    named = {"parameter": parameter, "column": column["from"], "kind": kind, "format": fmt}
    if kind in words["held"]:
        return _refused(words, words["held"][kind], **named)
    if fmt:
        if not _sorts(fmt, words["pattern"]):
            return _refused(words, "unsorted", **named)
        options = language["converter"]["options"].format(format=m_text(fmt), culture=m_text(column["culture"]))
        return words["text"].format(parameter=parameter, options=options), None
    if kind in words["unformatted"]:
        return _refused(words, words["unformatted"][kind], **named)
    if kind in words["kinds"]:
        return words["kinds"][kind].format(parameter=parameter), None
    return _refused(words, "undated", **named)


def _refused(words: dict, reason: str, **values: object) -> tuple[None, str]:
    held = words["reasons"][reason]
    return None, config.listed([held["text"].format(**values), *(o.format(**values) for o in held.get("options") or [])])


def _sorts(fmt: str, pattern: dict) -> bool:
    order, specifiers = pattern["order"], pattern["specifiers"]
    literals = [f"{re.escape(q)}[^{re.escape(q)}]*{re.escape(q)}?" for q in pattern["quotes"]]
    token = re.compile("|".join([*literals, f"{re.escape(pattern['escape'])}.", *(f"{re.escape(c)}+" for c in specifiers)]), re.S)
    fields = [(t[0], len(t)) for t in (m.group() for m in token.finditer(fmt)) if t[0] in specifiers]
    expected = list(order)[: len(fields)]
    return bool(fields) and [letter for letter, _ in fields] == expected and all(width in order[letter] for letter, width in fields)


def table_m(
    navigation: str, columns: list[dict], derived: list[dict] | None = None, filter_column: str | None = None, bounds: tuple[str, str] | None = None
) -> str:
    derived = derived or []
    language = config.data(*LANGUAGE)
    step, form, temporary = language["steps"], language["forms"], language["temporary"]
    sources = list(dict.fromkeys(c["from"] for c in columns))
    temp = {s: temporary["source"].format(index=i) for i, s in enumerate(sources)}
    held: dict[int, str] = {}
    copies: list[tuple[str, str]] = []
    for s in sources:
        for j, position in enumerate(p for p, c in enumerate(columns) if c["from"] == s):
            held[position] = temporary["copy"].format(source=temp[s], index=j) if j else temp[s]
            if j:
                copies.append((temp[s], held[position]))
    steps: list[tuple[str, str]] = []
    previous = _step(steps, step["raw"], navigation.strip())
    if filter_column:
        start, end = bounds or (language["range"]["start"], language["range"]["end"])
        filtered = form["filtered"].format(previous=previous, column=m_text(filter_column), start=start, end=end)
        previous = _step(steps, step["filtered"], filtered)
    previous = _step(steps, step["kept"], form["kept"].format(previous=previous, columns=_list(language, [m_text(s) for s in sources])))
    previous = _step(steps, step["named"], form["rename"].format(previous=previous, pairs=_pairs(language, [(s, temp[s]) for s in sources])))
    for k, (original, copy) in enumerate(copies):
        previous = _step(steps, step["copied"].format(index=k), form["copied"].format(previous=previous, column=m_text(original), copy=m_text(copy)))
    renames = [(held[i], c["name"]) for i, c in enumerate(columns)]
    previous = _step(steps, step["renamed"], form["rename"].format(previous=previous, pairs=_pairs(language, renames)))
    typed = [c for c in columns if not c.get("format")]
    for k, culture in enumerate(dict.fromkeys(c["culture"] for c in typed)):
        pairs = _list(language, [_list(language, [m_text(c["name"]), M_TYPES[c["kind"]]]) for c in typed if c["culture"] == culture])
        previous = _step(steps, step["typed"].format(index=k), form["typed"].format(previous=previous, pairs=pairs, culture=m_text(culture)))
    formatted = [c for c in columns if c.get("format")]
    if formatted:
        transforms = [_list(language, [m_text(c["name"]), converter(c["kind"], c["culture"], c["format"]), M_TYPES[c["kind"]]]) for c in formatted]
        previous = _step(steps, step["converted"], form["converted"].format(previous=previous, transforms=_list(language, transforms)))
    for k, c in enumerate(derived):
        expression = form["derived"].format(previous=previous, name=m_text(c["name"]), expression=c["m"].strip(), type=M_TYPES[c["kind"]])
        previous = _step(steps, step["derived"].format(index=k), expression)
    ordered = [c["name"] for c in columns] + [c["name"] for c in derived]
    result = _step(steps, step["selected"], form["selected"].format(previous=previous, columns=_list(language, [m_text(n) for n in ordered])))
    body = ",\n".join(f"    {name} = {_indent(expr)}" for name, expr in steps)
    return f"let\n{body}\nin\n    {result}"


def _step(steps: list[tuple[str, str]], name: str, expression: str) -> str:
    steps.append((name, expression))
    return name


def _list(language: dict, items: list[str]) -> str:
    shape = language["list"]
    return f"{shape['open']}{shape['separator'].join(items)}{shape['close']}"


def _pairs(language: dict, pairs: list[tuple[str, str]]) -> str:
    return _list(language, [_list(language, [m_text(a), m_text(b)]) for a, b in pairs])


def renamed(m: str, old: str, new: str) -> str:
    return f"let\n    Renamed = {_indent(m.strip())}\nin\n    Table.RenameColumns(Renamed, {{{{{m_text(old)}, {m_text(new)}}}}})"


def _indent(expr: str) -> str:
    return expr.replace("\n", "\n        ")


_INT64 = re.compile(r"[+-]?[0-9]+")
_REAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_CURRENCY = Decimal("922337203685477.5807")


def key(raw: str, column_type: str, blank_allowed: bool = True) -> tuple[str, object]:
    text = str(raw)
    if column_type == "int64":
        if not _INT64.fullmatch(text.strip()):
            raise ValueError(f"label key '{raw}' is not an integer, but the key column is int64")
        number = int(text.strip())
        if not -(2**63) <= number < 2**63:
            raise ValueError(f"label key '{raw}' is outside the int64 range")
        return str(number), number
    if column_type == "double":
        number = float(text.strip()) if _REAL.fullmatch(text.strip()) else None
        if number is None or not math.isfinite(number):
            raise ValueError(f"label key '{raw}' is not a finite number, but the key column is double")
        return repr(number + 0.0), number
    if column_type == "decimal":
        if not _REAL.fullmatch(text.strip()):
            raise ValueError(f"label key '{raw}' is not a number, but the key column is decimal")
        number = Decimal(text.strip())
        if abs(number) > _CURRENCY or number != number.quantize(Decimal("0.0001")):
            raise ValueError(f"label key '{raw}' must fit a decimal column: at most 4 decimal places, within ±{_CURRENCY}")
        return format(number.normalize() + 0, "f"), number
    if column_type == "boolean":
        if text.strip().lower() in _TRUE:
            return "TRUE()", True
        if text.strip().lower() in _FALSE:
            return "FALSE()", False
        raise ValueError(f"label key '{raw}' is not true/false, but the key column is boolean")
    if column_type == "dateTime":
        raise ValueError("labels on date or datetime key columns are not supported; use expr")
    if not blank_allowed and not text.strip():
        raise ValueError("a blank label key never matches: blank codes take `else`")
    return dax.string(text), text.lower()


def labels(table: str, key_column: str, pairs: list[tuple[str, str]], otherwise: str | None, else_sort: str) -> tuple[str, str]:
    ref = dax.column(table, key_column)
    order = list(dict.fromkeys(label.lower() for _, label in pairs))
    if otherwise is not None and otherwise.lower() not in order:
        order = [otherwise.lower(), *order] if else_sort == "first" else [*order, otherwise.lower()]
    cases = ", ".join(f"{lit}, {dax.string(label)}" for lit, label in pairs)
    sort_cases = ", ".join(f"{lit}, {order.index(label.lower()) + 1}" for lit, label in pairs)
    if otherwise is not None:
        fallback, sort_fallback = dax.string(otherwise), str(order.index(otherwise.lower()) + 1)
        label_expr = f"VAR k = {ref} RETURN IF(ISBLANK(k), {fallback}, SWITCH(k, {cases}, {fallback}))"
        sort_expr = f"VAR k = {ref} RETURN IF(ISBLANK(k), {sort_fallback}, SWITCH(k, {sort_cases}, {sort_fallback}))"
        return label_expr, sort_expr
    by_label = ", ".join(f"{dax.string(label)}, {order.index(label.lower()) + 1}" for label in dict.fromkeys(label for _, label in pairs))
    label_expr = f'VAR k = {ref} RETURN IF(ISBLANK(k), BLANK(), SWITCH(k, {cases}, "" & k))'
    sort_expr = f'VAR k = {ref} RETURN IF(ISBLANK(k), BLANK(), SWITCH(k, {sort_cases}, SWITCH("" & k, {by_label}, {len(order) + 1})))'
    return label_expr, sort_expr


def count_measure(expr: str, functions: list[str], counts: set[str] | None = None) -> bool:
    tokens = [(kind, text) for kind, _, text in dax.tokens(expr) if kind != "comment" and not (kind == "other" and text.isspace())]
    i = 0
    while i < len(tokens) and (tokens[i] == ("other", "(") or (tokens[i][0] == "word" and tokens[i][1].lower() == "calculate")):
        i += 1
    if i >= len(tokens):
        return False
    kind, text = tokens[i]
    if kind == "word":
        return text.lower() in {f.lower() for f in functions}
    if kind != "bracket":
        return False
    following = tokens[i + 1][1] if i + 1 < len(tokens) else ""
    return text[1:-1].replace("]]", "]") in (counts or set()) and following in (",", ")", "")


def count_measures(measures: list[Measure], functions: list[str]) -> set[str]:
    counts: set[str] = set()
    candidates = [m for m in measures if not m.zero_for]
    grown = True
    while grown:
        grown = False
        for m in candidates:
            if m.name not in counts and count_measure(m.expr, functions, counts):
                counts.add(m.name)
                grown = True
    return counts


def zero_display(base: str) -> str:
    reference = "[" + base.replace("]", "]]") + "]"
    return f"VAR {_ZERO_VARIABLE} = {reference} RETURN IF(ISBLANK({_ZERO_VARIABLE}), 0, {_ZERO_VARIABLE})"


def zero_display_base(expr: str) -> str | None:
    match = _ZERO_DISPLAY.match(expr or "")
    return match.group(2).replace("]]", "]") if match else None


def companions(measures: list[Measure], rules: dict) -> list[Measure]:
    settings = rules.get("card_zero")
    if not isinstance(settings, dict) or not settings.get("functions") or not settings.get("suffix"):
        raise SpecError("the report template's rules.yaml needs `card_zero` with `suffix` and `functions`")
    functions, suffix = settings["functions"], str(settings["suffix"])
    counts = count_measures(measures, functions)
    return [
        Measure(f"{m.name}{suffix}", zero_display(m.name), m.format, m.folder, True, None, zero_for=m.name)
        for m in measures
        if not m.hidden and m.name in counts
    ]


def comparisons(measures: list[Measure], spec: dict | None, rules: dict) -> list[Measure]:
    names = (spec or {}).get("prior_year") or []
    if not names:
        return []
    words, draft = rules.get("prior_year"), rules.get("draft")
    if not isinstance(words, dict) or not isinstance(draft, dict):
        raise SpecError("compare: prior_year needs the report template's rules.yaml `prior_year` and `draft` sections")
    by_name = {m.name: m for m in measures}
    out: list[Measure] = []
    for name in names:
        m = by_name.get(str(name))
        if m is None:
            continue
        base = "[" + m.name.replace("]", "]]") + "]"
        folder = str(words["folder"]) or m.folder
        prior = Measure(
            str(words["name"]).format(measure=m.name),
            f"CALCULATE({base}, SAMEPERIODLASTYEAR('{str(draft['date_table']).replace(chr(39), chr(39) * 2)}'[{draft['date_column']}]))",
            m.format,
            folder,
            False,
            str(words["description"]).format(measure=m.name),
        )
        prior_ref = "[" + prior.name.replace("]", "]]") + "]"
        if "%" in (m.format or ""):
            delta = Measure(
                str(words["change_name"]).format(measure=m.name),
                f"({base} - {prior_ref}) * {words['points_scale']}",
                str(words["points_format"]),
                folder,
                False,
                str(words["points_description"]).format(measure=m.name),
            )
        else:
            delta = Measure(
                str(words["change_name"]).format(measure=m.name),
                f"DIVIDE({base} - {prior_ref}, {prior_ref})",
                str(words["change_format"]),
                folder,
                False,
                str(words["change_description"]).format(measure=m.name),
            )
        out += [prior, delta]
    return out
