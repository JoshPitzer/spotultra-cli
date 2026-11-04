import re
import string
from datetime import date

import yaml

_WORDS = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|[_\s]+")
_NATIVE = {"Int64": "int64", "Double": "double", "Boolean": "boolean", "DateTime": "datetime", "Date": "date", "Decimal": "decimal"}
_HINT = {"datetime": "datetime", "datetimezone": "datetime", "date": "date", "number": "double", "logical": "boolean"}
_CALENDAR = """let
    D = List.Dates(#date({start}, 1, 1), {days}, #duration(1, 0, 0, 0)),
    T = Table.FromList(D, Splitter.SplitByNothing(), type table [{date} = date]),
    Y = Table.AddColumn(T, "{year}", each Date.Year([{date}]), Int64.Type),
    Q = Table.AddColumn(Y, "{quarter}", each {quarter_m}, type text),
    M = Table.AddColumn(Q, "{month}", each Date.ToText([{date}], [Format = "{month_format}", Culture = "{culture}"]), type text),
    S = Table.AddColumn(M, "{month_sort}", each Date.Year([{date}]) * 100 + Date.Month([{date}]), Int64.Type),
    B = Table.AddColumn(S, "{month_start}", each Date.StartOfMonth([{date}]), type date)
in
    B"""


def words(name: str, split: bool = True) -> str:
    return " ".join(part for part in _WORDS.split(str(name)) if part) if split else str(name)


def model_yaml(name: str, profile: dict, source: dict, rules: dict) -> str:
    draft, culture = rules["draft"], str(rules["model"]["culture"])
    split = bool(draft["split_words"])
    date_table, date_column, calendar, freshness_table = (str(draft[k]) for k in ("date_table", "date_column", "calendar_expression", "freshness_table"))
    tables = [t for t in profile.get("tables") or [] if t.get("columns")]
    joins = profile.get("joins") or []
    keys = {ref for j in joins for ref in (j["from"], j["to"])}
    names = {t["name"]: words(t["name"], split) for t in tables}
    calendar_m = _calendar(tables, draft, culture, date_column)
    out = [
        f"name: {_scalar(name)}",
        f"culture: {culture}",
        "expressions:",
        f"  {_key(calendar)}: |",
        *(f"    {line}" for line in calendar_m.splitlines()),
        "tables:",
    ]
    dates: list[tuple[str, str]] = []
    column_names: dict[tuple[str, str], str] = {}
    for table in tables:
        out.append(f"  {_key(names[table['name']])}:")
        out.append(f"    source: {_source(table)}")
        out.append("    columns:")
        for column in table["columns"]:
            for display, spec, note in _column(table, column, f"{table['name']}[{column['name']}]" in keys, draft):
                column_names[(table["name"], column["name"])] = column_names.get((table["name"], column["name"]), display)
                line = f"      {_key(display)}: {spec}"
                out.append(f"{line}  # {note}" if note else line)
                if spec_type(spec) == "date":
                    dates.append((names[table["name"]], display))
    if source.get("freshness_m"):
        out += [
            f"  {_key(freshness_table)}:",
            "    m: |",
            *(f"      {line}" for line in str(source["freshness_m"]).strip().splitlines()),
            "    columns: {Name: string, LastModifiedUtc: datetime}",
        ]
    date_columns = {
        date_column: "date",
        str(draft["year"]): "int64",
        str(draft["quarter"]): "string",
        str(draft["month"]): {"type": "string", "sort_by": str(draft["month_sort"])},
        str(draft["month_sort"]): "int64 hidden",
        str(draft["month_start"]): {"type": "date", "format": str(draft["month_start_format"])},
    }
    out += [f"  {_key(date_table)}:", f"    m: {_scalar(calendar)}", f"    columns: {_flow(date_columns)}"]
    out.append("measures:")
    if source.get("freshness_m"):
        fresh = draft["freshness"]
        freshness = {
            "name": str(fresh["name"]),
            "expr": f"MIN('{freshness_table.replace(chr(39), chr(39) * 2)}'[LastModifiedUtc])",
            "format": str(fresh["format"]),
            "folder": str(fresh["folder"]),
        }
        out.append("  - " + _flow(freshness | {"desc": str(fresh["description"])}))
    out.append("  # add the requirement's measures here: {name, expr, format, folder, desc}")
    out.append("relationships:")
    rows = {t["name"]: t.get("rows") or 0 for t in tables}
    connected: dict[str, str] = {}

    def root(name: str) -> str:
        while connected.get(name, name) != name:
            name = connected[name]
        return name

    for j in sorted(joins, key=lambda j: -rows.get(_split(j["from"])[0], 0)):
        a, b = _split(j["from"]), _split(j["to"])
        line = f"  - {names[a[0]]}[{column_names.get(a, words(a[1], split))}] -> {names[b[0]]}[{column_names.get(b, words(b[1], split))}]"
        if a[0] == b[0]:
            hint = "a hierarchy: resolve with a LOOKUPVALUE column" if _hierarchy(j, tables) else "a value coincidence"
            out.append(f"  # {line.strip()}  # same table ({hint}); Power BI has no self-relationships")
        elif root(a[0]) == root(b[0]):
            out.append(f"{line} inactive  # second active path between these tables; one must stay inactive")
        else:
            connected[root(a[0])] = root(b[0])
            out.append(line)
    for table, column in dates:
        out.append(f"  - {table}[{column}] -> {date_table}[{date_column}] inactive")
    if dates:
        out.append("  # activate the reporting date of each fact table (one active path); the others stay inactive for USERELATIONSHIP")
    return "\n".join(out) + "\n"


def spec_type(spec: str) -> str | None:
    match = re.search(r"\btype: (\w+)", spec)
    return match.group(1) if match else None


def _column(table: dict, column: dict, is_key: bool, draft: dict) -> list[tuple[str, str, str | None]]:
    raw, display = column["name"], words(column["name"], bool(draft["split_words"]))
    kind, fmt = _kind(column)
    hours = next((t["hours"] for t in table.get("times") or [] if t["column"] == raw), None)
    spec: dict = {}
    if display != raw:
        spec["from"] = raw
    note = None
    if kind in ("datetime", "date"):
        date_only = kind == "date" or (hours is not None and set(hours) <= {"0"})
        if date_only:
            spec |= {"type": "date"} | ({"format": fmt} if fmt else {})
            return [(display, _flow({"from": raw} | spec if display == raw else spec), None)]
        base = re.sub(r"\s*Date(Time)?$", "", display) or display
        stamp = {**({"from": raw}), "type": "datetime", **({"format": fmt} if fmt else {})}
        stamp_name, date_name = f"{base}{draft['datetime_suffix']}", f"{base}{draft['date_suffix']}"
        return [
            (stamp_name, _flow(stamp), None),
            (date_name, _flow({"m": f"DateTime.Date([{stamp_name}])", "type": "date"}), None),
        ]
    if kind and kind != "string":
        spec["type"] = kind
    if fmt and kind in ("double", "boolean"):
        spec["format"] = fmt
    if is_key or (column.get("distinct") == table.get("rows") and raw.upper().endswith("ID")):
        spec["hidden"] = True
    values = column.get("values")
    if values and kind in (None, "string") and len(values) <= 15 and (column.get("maxlen") or 0) <= 8:
        note = "codes: " + ", ".join(f"{v['value']} ({v['count']})" for v in values) + "; map with labels: {CODE: Label}"
    return [(display, _flow(spec) if spec else "string", note)]


def _kind(column: dict) -> tuple[str | None, str | None]:
    native = column.get("type")
    hint = str(column.get("parses_as") or "")
    if hint:
        head, _, _ = hint.partition(" (")
        kind, _, fmt = head.partition(" ")
        if kind in _HINT:
            return _HINT[kind], fmt or None
    if native == "Double" and _integral(column) and str(column["name"]).upper().endswith("ID"):
        return "int64", None
    return _NATIVE.get(native), None


def _integral(column: dict) -> bool:
    lo, hi = column.get("min"), column.get("max")
    return isinstance(lo, int | float) and isinstance(hi, int | float) and float(lo).is_integer() and float(hi).is_integer()


def _hierarchy(join: dict, tables: list[dict]) -> bool:
    a = _split(join["from"])
    table = next((t for t in tables if t["name"] == a[0]), None)
    column = next((c for c in table["columns"] if c["name"] == a[1]), None) if table else None
    rows = table.get("rows") or 0 if table else 0
    return bool(column and rows and (column.get("null") or 0) / rows >= 0.5)


def _calendar(tables: list[dict], draft: dict, culture: str, date_column: str) -> str:
    years = []
    largest = max((t.get("rows") or 0 for t in tables), default=0)
    for table in [t for t in tables if (t.get("rows") or 0) * 10 >= largest]:
        for column in table["columns"]:
            kind, _ = _kind(column)
            if kind in ("date", "datetime"):
                for bound in (column.get("min"), column.get("max")):
                    year = _year(bound)
                    if year:
                        years.append(year)
    start = min(years) if years else date.today().year - 2
    end = max(years) + 1 if years else date.today().year + 1
    days = (date(end + 1, 1, 1) - date(start, 1, 1)).days
    names = {k: str(draft[k]).replace('"', '""') for k in ("year", "quarter", "month", "month_format", "month_sort", "month_start")}
    column = date_column.replace('"', '""')
    return _CALENDAR.format(
        start=start, days=days, culture=culture.replace('"', '""'), date=column, quarter_m=_quarter_m(str(draft["quarter_label"]), column), **names
    )


def _quarter_m(label: str, date: str) -> str:
    parts = []
    for literal, field, _, _ in string.Formatter().parse(label):
        if literal:
            parts.append('"' + literal.replace('"', '""') + '"')
        if field == "year":
            parts.append(f"Text.From(Date.Year([{date}]))")
        elif field == "quarter":
            parts.append(f"Text.From(Date.QuarterOfYear([{date}]))")
    return " & ".join(parts) or '""'


def _year(value) -> int | None:
    match = re.match(r"^\s*(\d{4})-\d{2}-\d{2}", str(value or ""))
    return int(match.group(1)) if match and 1900 < int(match.group(1)) < 2100 else None


def _source(table: dict) -> str:
    meta = table.get("source") or {}
    if set(meta) <= {"Name"}:
        return _scalar(table["name"])
    return _flow(meta)


def _split(ref: str) -> tuple[str, str]:
    match = re.match(r"^(.*?)\[(.*)\]$", ref)
    return (match.group(1), match.group(2)) if match else (ref, ref)


def _flow(mapping: dict) -> str:
    return yaml.safe_dump(mapping, default_flow_style=True, sort_keys=False, width=10_000).strip()


def _scalar(value: str) -> str:
    return yaml.safe_dump(value, default_flow_style=True, width=10_000).strip().removesuffix("\n...")


def _key(name: str) -> str:
    return _scalar(name)
