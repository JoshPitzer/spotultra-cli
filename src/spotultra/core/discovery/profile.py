from datetime import date

from .. import dax, library
from . import models, typehints

_MAX_LISTED_VALUES = 15
_SAMPLE = 40
_LIMIT = 64
_C = models.COLUMNS
_A = library.spec_keys()["discovery"]["aliases"]
_P = library.exchange_names()["profile_record"]
_NUMERIC = {"Int64.Type", "Double.Type", "Decimal.Type", "Currency.Type", "Number.Type", "Int32.Type", "Int16.Type", "Int8.Type", "Percentage.Type"}


def readable(table: str) -> str:
    failed = f"{table}[{_C['failed']}]"
    return f"FILTER(ALL({failed}), ISBLANK({failed}))"


def failures_query(table: str) -> str:
    return f"EVALUATE FILTER('{table}', NOT ISBLANK('{table}'[{_C['failed']}]))"


def stats_query() -> str:
    v = f"'{models.VALUES}'"
    value = f"{v}[{_C['value']}]"
    low, high = dax.escaped(f"MIN({value})", _LIMIT), dax.escaped(f"MAX({value})", _LIMIT)
    counted = f"{dax.escaped(value)} & {dax.separator()} & CALCULATE(COUNTROWS({v}))"
    return (
        f'EVALUATE SUMMARIZECOLUMNS({v}[{_C["item"]}], {v}[{_C["column"]}], {readable(v)}, FILTER(ALL({value}), {value} <> ""),\n'
        f'    "nonblank", COUNTROWS({v}), "distinct", DISTINCTCOUNT({value}),\n'
        f'    "min", {low}, "max", {high},\n'
        f'    "nmin", MINX({v}, IFERROR(VALUE({value}), BLANK())), "nmax", MAXX({v}, IFERROR(VALUE({value}), BLANK())),\n'
        f'    "minlen", MINX({v}, LEN({value})), "maxlen", MAXX({v}, LEN({value})),\n'
        f'    "values", IF(DISTINCTCOUNT({value}) <= {_MAX_LISTED_VALUES} && MAXX({v}, LEN({value})) <= {_LIMIT}, '
        f"{dax.joined(f'VALUES({value})', counted, value)}))"
    )


def presence_query() -> str:
    v = f"'{models.VALUES}'"
    item, column, kind, value = (f"{v}[{_C[k]}]" for k in ("item", "column", "kind", "value"))
    present, empty = dax.string(_A["present"]), dax.string(_A["empty"])
    counted = f"{present}, COUNTROWS({v}), {empty}, CALCULATE(COUNTROWS({v}), LEN({value}) = 0)"
    return f"EVALUATE SUMMARIZECOLUMNS({item}, {column}, {kind}, {readable(v)}, {counted})"


def recency_query() -> str:
    v, t = f"'{models.VALUES}'", f"'{models.TIMES}'"
    item, column, value = (f"{v}[{_C[k]}]" for k in ("item", "column", "value"))
    dated = f"TREATAS(CALCULATETABLE(SUMMARIZE({t}, {t}[{_C['item']}], {t}[{_C['column']}]), {readable(t)}), {item}, {column})"
    latest = f"{dax.string(_A['latest'])}, MAXX({v}, IFERROR(DATEVALUE({value}), BLANK()))"
    return f"EVALUATE SUMMARIZECOLUMNS({item}, {column}, {dated}, {readable(v)}, {latest})"


def sample_query() -> str:
    v = f"'{models.VALUES}'"
    item, column, kind, value = (f"{v}[{_C[k]}]" for k in ("item", "column", "kind", "value"))
    sampled = f"SAMPLE({_SAMPLE}, VALUES({value}), {value}, ASC)"
    text = dax.string(library.spec_keys()["discovery"]["text_kind"])
    return (
        f"EVALUATE SUMMARIZECOLUMNS({item}, {column}, {readable(v)}, FILTER(ALL({kind}), {kind} = {text}), FILTER(ALL({value}), LEN({value}) > 0),\n"
        f'    "sample", {dax.joined(sampled, dax.escaped(value, _LIMIT), value)})'
    )


def summarize(
    listed: dict[int, dict],
    schema: list[dict],
    rows: list[dict],
    stats: list[dict],
    freshness: dict,
    presence: list[dict] | None = None,
    samples: list[dict] | None = None,
    times: list[dict] | None = None,
    pairs: list[dict] | None = None,
    latest: list[dict] | None = None,
) -> list[dict]:
    item, col = _C["item"], _C["column"]
    counts = {r[item]: r[_C["rows"]] or 0 for r in rows}
    by_column = {(s[item], s[col]): s for s in stats}
    kinds: dict[tuple[str, str], dict[str, int]] = {}
    empty: dict[tuple[str, str], int] = {}
    for r in presence or []:
        key = (r[item], r[col])
        kinds.setdefault(key, {})[r[_C["kind"]]] = r[_A["present"]] or 0
        empty[key] = empty.get(key, 0) + (r["empty"] or 0)
    sampled = {(r[item], r[col]): dax.split_joined(r[_A["sample"]]) for r in samples or []}
    hours: dict[str, dict[str, dict[str, int]]] = {}
    for r in times or []:
        if r.get(_C["hour"]) is not None:
            hours.setdefault(r[item], {}).setdefault(r[col], {})[str(int(r[_C["hour"]]))] = int(r[_C["rows"]] or 0)
    newest: dict[int, tuple[str, str]] = {}
    for r in latest or []:
        latest_value = r.get(_A["latest"])
        if latest_value and (r[item] not in newest or str(latest_value) > newest[r[item]][1]):
            newest[r[item]] = (r[col], str(latest_value)[: len(date.min.isoformat())])
    equal: dict[int, list[dict]] = {}
    for r in pairs or []:
        found = {_P["column"]: r[col], _P["other"]: r[_C["other"]], _P["equal"]: int(r[_C["equal"]] or 0), _P["rows"]: int(r[_C["rows"]] or 0)}
        equal.setdefault(r[item], []).append(found)
    profiles = []
    for position, t in listed.items():
        name, total = t[_C["name"]], counts.get(position, 0)
        columns = []
        for c in sorted((s for s in schema if s[item] == position), key=lambda s: s[_C["position"]]):
            key = (position, c[_C["name"]])
            s = by_column.get(key, {})
            numeric = c["TypeName"] in _NUMERIC
            native = c["TypeName"].replace(".Type", "")
            hint = ""
            low, high = _single(s.get("min")), _single(s.get("max"))
            if native in typehints.TEXT_TYPES:
                values, unparsed = sampled.get(key, ([], 0))
                hint = typehints.infer([low, high, *values], unparsed)
            column = {
                "name": c["Name"],
                "type": native,
                "blank": total - (s.get("nonblank") or 0),
                "distinct": s.get("distinct") or 0,
                "min": s.get("nmin") if numeric else low,
                "max": s.get("nmax") if numeric else high,
                "minlen": s.get("minlen"),
                "maxlen": s.get("maxlen"),
                "values": _listed(s.get("values")),
                "parses_as": hint,
            }
            if presence is not None:
                present = sum(kinds.get(key, {}).values())
                column["null"] = total - present
                column["empty"] = empty.get(key, 0)
                if native == "Any":
                    column["kinds"] = typehints.kinds(kinds.get(key, {}))
            columns.append(column)
        entry = {"name": name, "rows": total, "last_modified_utc": freshness.get(name), "source": dict(t), "columns": columns}
        entry[_P["position"]] = position
        if position in hours:
            entry[_P["times"]] = [{_P["column"]: c, _P["hours"]: h} for c, h in hours[position].items()]
        if position in equal:
            entry[_P["equal"]] = equal[position]
        if position in newest:
            entry[_P["latest_date"]], entry[_P["latest_column"]] = newest[position][1], newest[position][0]
        profiles.append(entry)
    return profiles


def recency(profiles: list[dict], gap_days: int) -> dict | None:
    rows = []
    for t in profiles:
        if not t.get("last_modified_utc") or not t.get("latest_date"):
            continue
        written = _date(str(t["last_modified_utc"]))
        gap = (written - _date(t["latest_date"])).days if written else None
        rows.append(
            {"table": t["name"], "written": written.isoformat() if written else None, "latest": t["latest_date"], "column": t["latest_column"], "gap_days": gap}
        )
    if not rows:
        return None
    widest = max((r["gap_days"] for r in rows if r["gap_days"] is not None), default=0)
    return {"threshold_days": gap_days, "tables": rows, "decision_needed": widest > gap_days}


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _single(text: str | None) -> str | None:
    values, _ = dax.split_joined(text)
    return values[0] if len(values) == 1 else None


def _listed(text: str | None) -> list[dict] | None:
    if text is None:
        return None
    parts, _ = dax.split_joined(text)
    return [{"value": value, "count": int(count)} for value, count in zip(parts[::2], parts[1::2], strict=False)]
