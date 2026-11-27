import re
import string
from datetime import date

import yaml

from ... import config, datafiles
from .. import dax, library

_WORDS = re.compile(config.data(*datafiles.DISCOVERY_PROFILE)["patterns"]["words"])


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_DISCOVERY)


def _patterns() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["patterns"]


def _heuristics() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["draft"]


def _lines() -> dict:
    return _texts()["draft"]


def _profiled() -> dict:
    return library.exchange_names()["profile_record"]


def _types() -> dict:
    return config.data(*datafiles.FORMATS_TMDL)["column_types"]


def _m() -> dict:
    return config.data(*datafiles.LANGUAGES_M)


def _hinted() -> dict:
    kinds, types, values = config.data(*datafiles.DISCOVERY_PROFILE)["hints"]["kinds"], _types(), _m()["value_kinds"]
    return {
        kinds["datetime"]: types["datetime"],
        kinds["datetimezone"]: types["datetime"],
        kinds["date"]: types["date"],
        values["number"]: types["double"],
        values["logical"]: types["boolean"],
    }


def _native() -> dict:
    names, types = _m()["type_names"], _types()
    return {name: types[kind] for kind, name in names["native"].items()} | {name: types[kind] for name, kind in names["native_also"].items()}


def words(name: str, split: bool = True) -> str:
    return " ".join(part for part in _WORDS.split(str(name)) if part) if split else str(name)


def model_yaml(name: str, profile: dict, source: dict, rules: dict) -> str:
    draft, culture = rules["draft"], str(rules["model"]["culture"])
    split = bool(draft["split_words"])
    date_table, date_column, calendar, freshness_table = (str(draft[k]) for k in ("date_table", "date_column", "calendar_expression", "freshness_table"))
    p, lines, keys, types = _profiled(), _lines(), library.spec_keys()["model.yaml"], _types()
    members = library.exchange_names()["members"]
    fresh_m = library.spec_keys()["spotultra.yaml"]["freshness_m"]
    tables = [t for t in profile.get(p["tables"]) or [] if t.get(p["columns"])]
    joins = profile.get(p["joins"]) or []
    refs = {_endpoint(j, side, p) for j in joins for side in (p["from"], p["to"])}
    names = {t[p["name"]]: words(t[p["name"]], split) for t in tables}
    calendar_m = _calendar(tables, draft, culture, date_column)
    out = [
        lines["entry"].format(key=keys["name"], value=_scalar(name)),
        lines["entry"].format(key=keys["culture"], value=culture),
        lines["section"].format(key=keys["expressions"]),
        lines["expression"].format(name=_key(calendar)),
        *(lines["expression_line"].format(line=line) for line in calendar_m.splitlines()),
        lines["section"].format(key=keys["tables"]),
    ]
    dates, column_names = _table_lines(out, tables, p, names, refs, lines, keys, types, draft)
    _extra_tables(out, source, fresh_m, members, types, lines, keys, freshness_table, draft, date_table, date_column, calendar)
    _measure_lines(out, source, fresh_m, members, lines, keys, freshness_table, draft)
    _relationship_lines(out, tables, joins, p, names, column_names, dates, lines, keys, date_table, date_column)
    return "\n".join(out) + "\n"


def merged(summaries: dict, first: str) -> dict:
    p = _profiled()
    taken = {t[p["name"]] for t in summaries.get(first, {}).get(p["tables"]) or []}
    tables, joins = [], []
    for name, summary in summaries.items():
        renamed = {}
        for table in summary.get(p["tables"]) or []:
            held = table[p["name"]]
            shown = held if name == first or held not in taken else _lines()["source_table"].format(source=name, table=held)
            taken.add(shown)
            renamed[held] = shown
            meta = table.get(p["source"]) or {library.spec_keys()["discovery"]["columns"]["name"]: held}
            tables.append({**table, p["name"]: shown, p["source"]: meta, **({} if name == first else {p["from_source"]: name})})
        for join in summary.get(p["joins"]) or []:
            ends = [_endpoint(join, k, p) for k in (p["from"], p["to"])]
            joins.append({**join, **library.profile_link(*[(renamed.get(t, t), c) for t, c in ends])})
    return {p["tables"]: tables, p["joins"]: joins}


def _table_lines(out, tables, p, names, refs, lines, keys, types, draft) -> tuple[list, dict]:
    dates: list[tuple[str, str]] = []
    column_names: dict[tuple[str, str], str] = {}
    for table in tables:
        out.append(lines["table"].format(name=_key(names[table[p["name"]]])))
        out.append(lines["table_entry"].format(key=keys["source"], value=_source(table)))
        if table.get(p["from_source"]):
            out.append(lines["table_entry"].format(key=keys["from_source"], value=_scalar(table[p["from_source"]])))
        out.append(lines["table_section"].format(key=keys["columns"]))
        for column in table[p["columns"]]:
            for display, spec, note in _column(table, column, (table[p["name"]], column[p["name"]]) in refs, draft):
                held = (table[p["name"]], column[p["name"]])
                column_names[held] = column_names.get(held, display)
                line = lines["column"].format(name=_key(display), spec=spec)
                out.append(lines["noted"].format(line=line, note=note) if note else line)
                if spec_type(spec) == types["date"]:
                    dates.append((names[table[p["name"]]], display))
    return dates, column_names


def _extra_tables(out, source, fresh_m, members, types, lines, keys, freshness_table, draft, date_table, date_column, calendar) -> None:
    if source.get(fresh_m):
        columns = _flow({members["freshness_name"]: types["string"], members["freshness_modified"]: types["datetime"]})
        out += [
            lines["table"].format(name=_key(freshness_table)),
            lines["table_block"].format(key=keys["m"]),
            *(lines["table_block_line"].format(line=line) for line in str(source[fresh_m]).strip().splitlines()),
            lines["table_entry"].format(key=keys["columns"], value=columns),
        ]
    date_columns = {
        date_column: types["date"],
        str(draft["year"]): types["int64"],
        str(draft["quarter"]): types["string"],
        str(draft["month"]): {keys["type"]: types["string"], keys["sort_by"]: str(draft["month_sort"])},
        str(draft["month_sort"]): keys["shorthand"].format(type=types["int64"], hidden=keys["hidden"]),
        str(draft["month_start"]): {keys["type"]: types["date"], keys["format"]: str(draft["month_start_format"])},
    }
    out += [
        lines["table"].format(name=_key(date_table)),
        lines["table_entry"].format(key=keys["m"], value=_scalar(calendar)),
        lines["table_entry"].format(key=keys["columns"], value=_flow(date_columns)),
    ]


def _measure_lines(out, source, fresh_m, members, lines, keys, freshness_table, draft) -> None:
    out.append(lines["section"].format(key=keys["measures"]))
    if source.get(fresh_m):
        fresh = draft["freshness"]
        expression = config.data(*datafiles.LANGUAGES_DAX)["discovery"]["min"].format(value=dax.column(freshness_table, members["freshness_modified"]))
        freshness = {keys["name"]: str(fresh["name"]), keys["expr"]: expression, keys["format"]: str(fresh["format"]), keys["folder"]: str(fresh["folder"])}
        out.append(lines["item"].format(value=_flow(freshness | {keys["desc"]: str(fresh["description"])})))
    out.append(lines["commented"].format(line=lines["add_measures"]))


def _relationship_lines(out, tables, joins, p, names, column_names, dates, lines, keys, date_table, date_column) -> None:
    out.append(lines["section"].format(key=keys["relationships"]))
    rows = {t[p["name"]]: t.get(p["rows"]) or 0 for t in tables}
    connected: dict[str, str] = {}

    def root(name: str) -> str:
        while connected.get(name, name) != name:
            name = connected[name]
        return name

    def relationship(frm, col, to, key, inactive=False):
        pattern = _patterns()["member_delimiters"]
        frm = dax.table(frm) if re.search(pattern, frm) else frm
        to = dax.table(to) if re.search(pattern, to) else to
        value = lines["relationship"].format(from_table=frm, from_column=col, to_table=to, to_column=key)
        if inactive:
            value = lines["inactive"].format(line=value)
        return lines["item"].format(value=_scalar(value))

    least = config.data(*datafiles.DISCOVERY_PROFILE)["joins"]["min_coverage"]
    for j in sorted(joins, key=lambda j: -rows.get(_endpoint(j, p["from"], p)[0], 0)):
        a, b = _endpoint(j, p["from"], p), _endpoint(j, p["to"], p)
        if a not in column_names or b not in column_names:
            continue
        ends = (names[a[0]], column_names[a], names[b[0]], column_names[b])
        sparse = lines["sparse"].format(coverage=j[p["sparse"]], floor=least) if p["sparse"] in j else None
        if a[0] == b[0]:
            hint = lines["hierarchy"] if _hierarchy(j, tables) else lines["coincidence"]
            note = lines["self_join"].format(hint=hint)
            note = lines["notes"].format(first=note, second=sparse) if sparse else note
            out.append(lines["noted"].format(line=lines["commented"].format(line=relationship(*ends).strip()), note=note))
        elif sparse:
            out.append(lines["noted"].format(line=relationship(*ends, inactive=True), note=sparse))
        elif root(a[0]) == root(b[0]):
            out.append(lines["noted"].format(line=relationship(*ends, inactive=True), note=lines["second_path"]))
        else:
            connected[root(a[0])] = root(b[0])
            out.append(relationship(*ends))
    for table, column in dates:
        out.append(relationship(table, column, date_table, date_column, inactive=True))
    if dates:
        out.append(lines["commented"].format(line=lines["activate_dates"]))


def spec_type(spec: str) -> str | None:
    match = re.search(_patterns()["spec_type"], spec)
    return match.group(1) if match else None


def _column(table: dict, column: dict, is_key: bool, draft: dict) -> list[tuple[str, str, str | None]]:
    p, keys, types = _profiled(), library.spec_keys()["model.yaml"], _types()
    raw, display = column[p["name"]], words(column[p["name"]], bool(draft["split_words"]))
    kind, fmt = _kind(column)
    hours = next((t[p["hours"]] for t in table.get(p["times"]) or [] if t[p["column"]] == raw), None)
    spec: dict = {}
    if display != raw:
        spec[keys["from"]] = raw
    note = None
    if kind in (types["datetime"], types["date"]):
        date_only = kind == types["date"] or (hours is not None and set(hours) <= {"0"})
        if date_only:
            spec |= {keys["type"]: types["date"]} | ({keys["format"]: fmt} if fmt else {})
            return [(display, _flow({keys["from"]: raw} | spec if display == raw else spec), None)]
        base = re.sub(_patterns()["date_suffix"], "", display) or display
        stamp = {**({keys["from"]: raw}), keys["type"]: types["datetime"], **({keys["format"]: fmt} if fmt else {})}
        stamp_name, date_name = f"{base}{draft['datetime_suffix']}", f"{base}{draft['date_suffix']}"
        return [
            (stamp_name, _flow(stamp), None),
            (date_name, _flow({keys["m"]: _m()["draft"]["date_part"].format(column=stamp_name), keys["type"]: types["date"]}), None),
        ]
    if kind and kind != types["string"]:
        spec[keys["type"]] = kind
    if fmt and kind in (types["double"], types["boolean"]):
        spec[keys["format"]] = fmt
    unique = not table.get(p["sampled"]) and column.get(p["distinct"]) == table.get(p["rows"])
    if is_key or (unique and raw.upper().endswith(_heuristics()["key_suffix"])):
        spec[keys["hidden"]] = True
    values = column.get(p["values"])
    listed = config.data(*datafiles.DISCOVERY_PROFILE)["limits"]["listed_values"]
    if values and kind in (None, types["string"]) and len(values) <= listed and (column.get(p["maxlen"]) or 0) <= _heuristics()["code_chars"]:
        texts = _texts()
        shown = library.exchange_texts()["joins"]["list"].join(texts["profile"]["value"].format(value=v[p["value"]], count=v[p["count"]]) for v in values)
        note = texts["draft"]["codes"].format(values=shown)
    return [(display, _flow(spec) if spec else types["string"], note)]


def _kind(column: dict) -> tuple[str | None, str | None]:
    p, lines = _profiled(), _lines()
    native = column.get(p["type"])
    hint = str(column.get(p["parses_as"]) or "")
    if hint:
        head, _, _ = hint.partition(lines["hint_share"])
        kind, _, fmt = head.partition(lines["hint_format"])
        hinted = _hinted()
        if kind in hinted:
            return hinted[kind], fmt or None
    if native == _m()["type_names"]["native"]["double"] and _integral(column) and str(column[p["name"]]).upper().endswith(_heuristics()["key_suffix"]):
        return _types()["int64"], None
    return _native().get(native), None


def _integral(column: dict) -> bool:
    p = _profiled()
    lo, hi = column.get(p["min"]), column.get(p["max"])
    return isinstance(lo, int | float) and isinstance(hi, int | float) and float(lo).is_integer() and float(hi).is_integer()


def _hierarchy(join: dict, tables: list[dict]) -> bool:
    p = _profiled()
    a = _endpoint(join, p["from"], p)
    table = next((t for t in tables if t[p["name"]] == a[0]), None)
    column = next((c for c in table[p["columns"]] if c[p["name"]] == a[1]), None) if table else None
    rows = table.get(p["rows"]) or 0 if table else 0
    return bool(column and rows and (column.get(p["null"]) or 0) / rows >= _heuristics()["hierarchy_null_share"])


def _calendar(tables: list[dict], draft: dict, culture: str, date_column: str) -> str:
    p = _profiled()
    years = []
    largest = max((t.get(p["rows"]) or 0 for t in tables), default=0)
    for table in [t for t in tables if (t.get(p["rows"]) or 0) * _heuristics()["calendar_rows"] >= largest]:
        for column in table[p["columns"]]:
            kind, _ = _kind(column)
            if kind in (_types()["date"], _types()["datetime"]):
                for bound in (column.get(p["min"]), column.get(p["max"])):
                    year = _year(bound)
                    if year:
                        years.append(year)
    margins = _heuristics()["calendar_margins"]
    if years:
        start, latest = min(years), max(years)
    else:
        latest = date.today().year
        start = latest - margins["fallback_years_before"]
    end = latest + margins["years_after"]
    days = (date(end + 1, 1, 1) - date(start, 1, 1)).days
    lexical = _m()["lexical"]
    quote, escaped = lexical["quote"], lexical["escaped_quote"]
    names = {k: str(draft[k]).replace(quote, escaped) for k in ("year", "quarter", "month", "month_format", "month_sort", "month_start")}
    column = date_column.replace(quote, escaped)
    return _m()["draft"]["calendar"].format(
        start=start, days=days, culture=culture.replace(quote, escaped), date=column, quarter_m=_quarter_m(str(draft["quarter_label"]), column), **names
    )


def _quarter_m(label: str, date: str) -> str:
    forms, lexical = _m()["draft"], _m()["lexical"]
    quote, escaped = lexical["quote"], lexical["escaped_quote"]
    parts = []
    for literal, field, _, _ in string.Formatter().parse(label):
        if literal:
            parts.append(quote + literal.replace(quote, escaped) + quote)
        if field == "year":
            parts.append(forms["year"].format(date=date))
        elif field == "quarter":
            parts.append(forms["quarter"].format(date=date))
    return forms["join"].join(parts) or forms["empty"]


def _year(value) -> int | None:
    match = re.match(_patterns()["iso_date"], str(value or ""))
    years = _heuristics()["years"]
    return int(match.group(1)) if match and years["after"] < int(match.group(1)) < years["before"] else None


def _source(table: dict) -> str:
    p = _profiled()
    meta, name = table.get(p["source"]) or {}, library.spec_keys()["discovery"]["columns"]["name"]
    if set(meta) <= {name}:
        return _scalar(meta.get(name, table[p["name"]]))
    return _flow(meta)


def _endpoint(link: dict, side: str, keys: dict) -> tuple[str, str]:
    parts = link.get(keys["endpoints"], {}).get(side)
    if parts is not None:
        return tuple(parts)
    ref = link[side]
    match = re.match(_patterns()["table_column"], ref)
    return (match.group(1), match.group(2)) if match else (ref, ref)


def _flow(mapping: dict) -> str:
    return yaml.safe_dump(mapping, default_flow_style=True, sort_keys=False, width=10_000).strip()


def _scalar(value: str) -> str:
    return yaml.safe_dump(value, default_flow_style=True, width=10_000).strip().removesuffix("\n...")


def _key(name: str) -> str:
    return _scalar(name)
