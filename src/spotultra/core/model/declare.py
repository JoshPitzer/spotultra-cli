import math
import re
from decimal import Decimal

from ... import config, datafiles
from ...errors import SpecError
from .. import dax, mcode
from .semantic import Measure

SPEC_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["project_paths"]["model"]
M_TYPES = config.data(*datafiles.LANGUAGES_M)["column_types"]


def m_text(value: str) -> str:
    return mcode.text(value)


def converter(kind: str, culture: str, fmt: str) -> str:
    words = config.data(*datafiles.LANGUAGES_M)["converter"]
    shape = words["kinds"][kind]
    options = words["options"].format(format=m_text(fmt), culture=m_text(culture))
    if words["zone_specifier"] in fmt:
        parsed = words["zoned"]
    elif "untimed" in shape and not re.search(words["time_part"], fmt):
        parsed = shape["untimed"]
    else:
        parsed = words["timed"]
    moment = words["moment"].format(parsed=parsed.format(options=options))
    return words["function"].format(body=shape["body"].format(moment=moment))


def bound(parameter: str, column: dict | None) -> tuple[str | None, str | None]:
    language = config.data(*datafiles.LANGUAGES_M)
    words = language["bound"]
    if column is None:
        return _refused(words, "unread", parameter=parameter)
    kind, fmt = column["kind"], column.get("format")
    named = {"parameter": parameter, "column": column["from"], "kind": kind, "format": fmt}
    if column.get("key"):
        return _key(words, parameter, column["key"], named)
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


def key_pattern(kind: str, fmt: str) -> bool:
    words = config.data(*datafiles.LANGUAGES_M)["bound"]
    return kind in words["keys"]["kinds"] and _pure(fmt, words["pattern"])


def _key(words: dict, parameter: str, fmt: str, named: dict) -> tuple[str | None, str | None]:
    keys = words["keys"]
    fields = _fields(fmt, words["pattern"])
    if not _sorts(fmt, words["pattern"]) or any(letter not in keys["parts"] for letter, _ in fields):
        return _refused(words, "key_unsorted", **{**named, "format": fmt})
    widths = [sum(width for _, width in fields[i + 1 :]) for i in range(len(fields))]
    parts = [
        keys["scaled"].format(part=keys["parts"][letter].format(parameter=parameter), scale=keys["base"] ** later)
        if later
        else keys["parts"][letter].format(parameter=parameter)
        for (letter, _), later in zip(fields, widths, strict=True)
    ]
    return keys["joined"].join(parts), None


def _tokens(fmt: str, pattern: dict) -> list[str]:
    literals = [pattern["literal"].format(quote=re.escape(q)) for q in pattern["quotes"]]
    pieces = [
        *literals,
        pattern["escaped"].format(escape=re.escape(pattern["escape"])),
        *(pattern["run"].format(specifier=re.escape(c)) for c in pattern["specifiers"]),
    ]
    token = re.compile(pattern["either"].join(pieces), re.S)
    return [m.group() for m in token.finditer(fmt)]


def _fields(fmt: str, pattern: dict) -> list[tuple[str, int]]:
    return [(t[0], len(t)) for t in _tokens(fmt, pattern) if t[0] in pattern["specifiers"]]


def _pure(fmt: str, pattern: dict) -> bool:
    fields = _fields(fmt, pattern)
    return bool(fields) and "".join(letter * width for letter, width in fields) == fmt


def _sorts(fmt: str, pattern: dict) -> bool:
    order = pattern["order"]
    fields = _fields(fmt, pattern)
    expected = list(order)[: len(fields)]
    return bool(fields) and [letter for letter, _ in fields] == expected and all(width in order[letter] for letter, width in fields)


def table_m(
    navigation: str, columns: list[dict], derived: list[dict] | None = None, filter_column: str | None = None, bounds: tuple[str, str] | None = None
) -> str:
    derived = derived or []
    language = config.data(*datafiles.LANGUAGES_M)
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
    typed = [c for c in columns if not c.get("format") and not c.get("source_type")]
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
    return _let(language, steps, result)


def _step(steps: list[tuple[str, str]], name: str, expression: str) -> str:
    steps.append((name, expression))
    return name


def _list(language: dict, items: list[str]) -> str:
    shape = language["list"]
    return f"{shape['open']}{shape['separator'].join(items)}{shape['close']}"


def _pairs(language: dict, pairs: list[tuple[str, str]]) -> str:
    return _list(language, [_list(language, [m_text(a), m_text(b)]) for a, b in pairs])


def _let(language: dict, steps: list[tuple[str, str]], result: str) -> str:
    shape = language["let"]
    body = shape["separator"].join(shape["step"].format(name=name, expression=_indent(expr)) for name, expr in steps)
    return shape["form"].format(steps=body, result=result)


def renamed(m: str, old: str, new: str) -> str:
    language = config.data(*datafiles.LANGUAGES_M)
    step = language["steps"]["renamed"]
    return _let(language, [(step, m.strip())], language["forms"]["rename"].format(previous=step, pairs=_pairs(language, [(old, new)])))


def _indent(expr: str) -> str:
    shape = config.data(*datafiles.LANGUAGES_M)["let"]
    return expr.replace(shape["line"], shape["nested"])


_CURRENCY = Decimal("922337203685477.5807")


def key(raw: str, column_type: str, blank_allowed: bool = True) -> tuple[str, object]:
    text = str(raw)
    types, accepted = config.data(*datafiles.FORMATS_TMDL)["data_types"], config.data(*datafiles.MODEL_DECLARE)["label_keys"]
    literals, texts = config.data(*datafiles.LANGUAGES_DAX)["key_literals"], _texts()["label_keys"]
    if column_type == types["int64"]:
        if not re.fullmatch(accepted["integer"], text.strip()):
            raise ValueError(texts["integer"].format(raw=raw))
        number = int(text.strip())
        if not -(2**63) <= number < 2**63:
            raise ValueError(texts["int64_range"].format(raw=raw))
        return str(number), number
    if column_type == types["double"]:
        number = float(text.strip()) if re.fullmatch(accepted["real"], text.strip()) else None
        if number is None or not math.isfinite(number):
            raise ValueError(texts["finite"].format(raw=raw))
        return repr(number + 0.0), number
    if column_type == types["decimal"]:
        if not re.fullmatch(accepted["real"], text.strip()):
            raise ValueError(texts["number"].format(raw=raw))
        number = Decimal(text.strip())
        if abs(number) > _CURRENCY or number != number.quantize(Decimal("0.0001")):
            raise ValueError(texts["decimal"].format(raw=raw, limit=_CURRENCY))
        return literals["decimal"].format(value=number.normalize() + 0), number
    if column_type == types["boolean"]:
        if text.strip().lower() in accepted["true"]:
            return literals["true"], True
        if text.strip().lower() in accepted["false"]:
            return literals["false"], False
        raise ValueError(texts["boolean"].format(raw=raw))
    if column_type == types["datetime"]:
        raise ValueError(texts["dated"])
    if not blank_allowed and not text.strip():
        raise ValueError(texts["blank"])
    return dax.string(text), text.lower()


def labels(table: str, key_column: str, pairs: list[tuple[str, str]], otherwise: str | None, else_sort: str) -> tuple[str, str]:
    shape, separator = config.data(*datafiles.LANGUAGES_DAX)["labels"], config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"]
    first = config.data(*datafiles.PROJECT_SPEC_KEYS)[SPEC_FILE]["else_sorts"]["first"]
    ref = dax.column(table, key_column)
    order = list(dict.fromkeys(label.lower() for _, label in pairs))
    if otherwise is not None and otherwise.lower() not in order:
        order = [otherwise.lower(), *order] if else_sort == first else [*order, otherwise.lower()]
    cases = separator.join(shape["case"].format(key=lit, value=dax.string(label)) for lit, label in pairs)
    sort_cases = separator.join(shape["case"].format(key=lit, value=order.index(label.lower()) + 1) for lit, label in pairs)
    if otherwise is not None:
        fallback, sort_fallback = dax.string(otherwise), str(order.index(otherwise.lower()) + 1)
        label_expr = shape["switched"].format(ref=ref, fallback=fallback, cases=cases)
        sort_expr = shape["switched"].format(ref=ref, fallback=sort_fallback, cases=sort_cases)
        return label_expr, sort_expr
    by_label = separator.join(
        shape["case"].format(key=dax.string(label), value=order.index(label.lower()) + 1) for label in dict.fromkeys(label for _, label in pairs)
    )
    label_expr = shape["open_label"].format(ref=ref, cases=cases)
    sort_expr = shape["open_sort"].format(ref=ref, cases=sort_cases, labels=by_label, unknown=len(order) + 1)
    return label_expr, sort_expr


def count_measure(expr: str, functions: list[str], counts: set[str] | None = None) -> bool:
    language = config.data(*datafiles.LANGUAGES_DAX)
    words, references = language["counting"], language["references"]
    tokens = [(kind, text) for kind, _, text in dax.tokens(expr) if kind != "comment" and not (kind == "other" and text.isspace())]
    i = 0
    while i < len(tokens) and (tokens[i] == ("other", words["open"]) or (tokens[i][0] == "word" and tokens[i][1].lower() == words["wrapper"])):
        i += 1
    if i >= len(tokens):
        return False
    kind, text = tokens[i]
    if kind == "word":
        return text.lower() in {f.lower() for f in functions}
    if kind != "bracket":
        return False
    following = tokens[i + 1][1] if i + 1 < len(tokens) else ""
    return text[1:-1].replace(references["close_escaped"], references["close"]) in (counts or set()) and following in (*words["followers"], "")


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
    shape = config.data(*datafiles.LANGUAGES_DAX)["zero_display"]
    return shape["form"].format(variable=shape["variable"], reference=_reference(base))


def zero_display_base(expr: str) -> str | None:
    language = config.data(*datafiles.LANGUAGES_DAX)
    references = language["references"]
    match = re.match(language["zero_display"]["pattern"], expr or "", re.I | re.S)
    return match.group(2).replace(references["close_escaped"], references["close"]) if match else None


def _reference(name: str) -> str:
    references = config.data(*datafiles.LANGUAGES_DAX)["references"]
    return references["measure"].format(name=name.replace(references["close"], references["close_escaped"]))


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_MODEL)


def companions(measures: list[Measure], rules: dict) -> list[Measure]:
    settings = rules.get("card_zero")
    if not isinstance(settings, dict) or not settings.get("functions") or not settings.get("suffix"):
        raise SpecError(_texts()["template_rules"]["card_zero"])
    functions, suffix = settings["functions"], str(settings["suffix"])
    counts = count_measures(measures, functions)
    return [
        Measure(f"{m.name}{suffix}", zero_display(m.name), m.format, m.folder, True, None, zero_for=m.name)
        for m in measures
        if not m.hidden and m.name in counts
    ]


def comparisons(measures: list[Measure], spec: dict | None, rules: dict) -> list[Measure]:
    names = (spec or {}).get(config.data(*datafiles.PROJECT_SPEC_KEYS)[SPEC_FILE]["prior_year"]) or []
    if not names:
        return []
    words, draft = rules.get("prior_year"), rules.get("draft")
    if not isinstance(words, dict) or not isinstance(draft, dict):
        raise SpecError(_texts()["template_rules"]["prior_year"])
    forms, percent = config.data(*datafiles.LANGUAGES_DAX)["compare"], config.data(*datafiles.MODEL_DECLARE)["percent"]
    by_name = {m.name: m for m in measures}
    out: list[Measure] = []
    for name in names:
        m = by_name.get(str(name))
        if m is None:
            continue
        base = _reference(m.name)
        folder = str(words["folder"]) or m.folder
        prior = Measure(
            str(words["name"]).format(measure=m.name),
            forms["prior"].format(base=base, table=str(draft["date_table"]).replace(chr(39), chr(39) * 2), column=draft["date_column"]),
            m.format,
            folder,
            False,
            str(words["description"]).format(measure=m.name),
        )
        prior_ref = _reference(prior.name)
        if percent in (m.format or ""):
            delta = Measure(
                str(words["change_name"]).format(measure=m.name),
                forms["points"].format(base=base, prior=prior_ref, scale=words["points_scale"]),
                str(words["points_format"]),
                folder,
                False,
                str(words["points_description"]).format(measure=m.name),
            )
        else:
            delta = Measure(
                str(words["change_name"]).format(measure=m.name),
                forms["change"].format(base=base, prior=prior_ref),
                str(words["change_format"]),
                folder,
                False,
                str(words["change_description"]).format(measure=m.name),
            )
        out += [prior, delta]
    return out
