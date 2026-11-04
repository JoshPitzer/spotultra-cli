import math
import re
from decimal import Decimal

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


def m_text(value: str) -> str:
    return mcode.text(value)


def _options(fmt: str | None, culture: str) -> str:
    return f"[Format = {m_text(fmt)}, Culture = {m_text(culture)}]" if fmt else f"[Culture = {m_text(culture)}]"


def converter(kind: str, culture: str, fmt: str | None) -> str:
    utc = "DateTimeZone.RemoveZone(DateTimeZone.ToUtc(v))"
    if kind == "string":
        body = f"Text.From(v, {m_text(culture)})"
    elif kind == "int64":
        body = f"if v is text then Int64.From(Number.FromText(v, {m_text(culture)})) else Int64.From(v)"
    elif kind in ("double", "decimal"):
        wrap = "Currency.From" if kind == "decimal" else "Number.From"
        body = f"if v is text then {wrap}(Number.FromText(v, {m_text(culture)})) else {wrap}(v)"
    elif kind == "boolean":
        body = (
            'if v is logical then v else if v is text then (if List.Contains({"true", "yes", "y", "1", "t"}, Text.Lower(Text.Trim(v))) then true '
            'else if List.Contains({"false", "no", "n", "0", "f"}, Text.Lower(Text.Trim(v))) then false else error "not a boolean: " & v) '
            "else Logical.From(v)"
        )
    else:
        if fmt and "z" in fmt:
            parsed = f"DateTimeZone.RemoveZone(DateTimeZone.ToUtc(DateTimeZone.FromText(v, {_options(fmt, culture)})))"
        elif fmt and kind == "date" and not _TIME_PART.search(fmt):
            parsed = f"DateTime.From(Date.FromText(v, {_options(fmt, culture)}))"
        elif fmt:
            parsed = f"DateTime.FromText(v, {_options(fmt, culture)})"
        else:
            parsed = f"DateTime.From(v, {m_text(culture)})"
        moment = f"if v is datetimezone then {utc} else if v is text then {parsed} else DateTime.From(v)"
        body = f"if v is date then v else DateTime.Date({moment})" if kind == "date" else moment
    if kind == "string":
        return f'(x) => let v = if x is text and Text.Trim(x) = "" then null else x in if v = null then null else {body}'
    return f'(x) => let t = if x is text then Text.Trim(x) else x, v = if t = "" then null else t in if v = null then null else {body}'


def table_m(navigation: str, columns: list[dict], derived: list[dict] | None = None) -> str:
    derived = derived or []
    sources = list(dict.fromkeys(c["from"] for c in columns))
    temp = {s: f"__s{i}" for i, s in enumerate(sources)}
    steps = [
        ("Raw", navigation.strip()),
        ("Kept", f"Table.SelectColumns(Raw, {{{', '.join(m_text(s) for s in sources)}}}, MissingField.Error)"),
        ("Named", f"Table.RenameColumns(Kept, {{{', '.join('{' + m_text(s) + ', ' + m_text(temp[s]) + '}' for s in sources)}}})"),
    ]
    previous = "Named"
    for i, c in enumerate(columns):
        step = f"C{i}"
        convert = converter(c["kind"], c["culture"], c.get("format"))
        steps.append(
            (step, f"Table.AddColumn({previous}, {m_text(c['name'])}, each ({convert})(Record.Field(_, {m_text(temp[c['from']])})), {M_TYPES[c['kind']]})")
        )
        previous = step
    for i, c in enumerate(derived):
        step = f"D{i}"
        steps.append((step, f"Table.AddColumn({previous}, {m_text(c['name'])}, each {c['m'].strip()}, {M_TYPES[c['kind']]})"))
        previous = step
    ordered = [c["name"] for c in columns] + [c["name"] for c in derived]
    steps.append(("Selected", f"Table.SelectColumns({previous}, {{{', '.join(m_text(n) for n in ordered)}}})"))
    lenient = [c["name"] for c in [*columns, *derived] if not c.get("strict")]
    result = "Selected"
    if lenient:
        steps.append(("Clean", f"Table.ReplaceErrorValues(Selected, {{{', '.join('{' + m_text(n) + ', null}' for n in lenient)}}})"))
        result = "Clean"
    body = ",\n".join(f"    {name} = {_indent(expr)}" for name, expr in steps)
    return f"let\n{body}\nin\n    {result}"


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
