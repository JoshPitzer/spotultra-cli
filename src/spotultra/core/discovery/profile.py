from datetime import date

from .. import dax
from . import models, typehints

_MAX_LISTED_VALUES = 15
_SAMPLE = 40
_LIMIT = 64
_NUMERIC = {"Int64.Type", "Double.Type", "Decimal.Type", "Currency.Type", "Number.Type", "Int32.Type", "Int16.Type", "Int8.Type", "Percentage.Type"}


def stats_query() -> str:
    v = f"'{models.VALUES}'"
    value = f"{v}[Value]"
    low, high = dax.escaped(f"MIN({value})", _LIMIT), dax.escaped(f"MAX({value})", _LIMIT)
    counted = f"{dax.escaped(value)} & {dax.separator()} & CALCULATE(COUNTROWS({v}))"
    return (
        f'EVALUATE SUMMARIZECOLUMNS({v}[Table], {v}[Column], FILTER(ALL({value}), {value} <> ""),\n'
        f'    "nonblank", COUNTROWS({v}), "distinct", DISTINCTCOUNT({value}),\n'
        f'    "min", {low}, "max", {high},\n'
        f'    "nmin", MINX({v}, IFERROR(VALUE({value}), BLANK())), "nmax", MAXX({v}, IFERROR(VALUE({value}), BLANK())),\n'
        f'    "minlen", MINX({v}, LEN({value})), "maxlen", MAXX({v}, LEN({value})),\n'
        f'    "values", IF(DISTINCTCOUNT({value}) <= {_MAX_LISTED_VALUES} && MAXX({v}, LEN({value})) <= {_LIMIT}, '
        f"{dax.joined(f'VALUES({value})', counted, value)}))"
    )


def presence_query() -> str:
    v = f"'{models.VALUES}'"
    return f'EVALUATE SUMMARIZECOLUMNS({v}[Table], {v}[Column], {v}[Kind], "present", COUNTROWS({v}), "empty", CALCULATE(COUNTROWS({v}), LEN({v}[Value]) = 0))'


def recency_query() -> str:
    v, t = f"'{models.VALUES}'", f"'{models.TIMES}'"
    dated = f"TREATAS(SUMMARIZE({t}, {t}[Table], {t}[Column]), {v}[Table], {v}[Column])"
    return f'EVALUATE SUMMARIZECOLUMNS({v}[Table], {v}[Column], {dated}, "latest", MAXX({v}, IFERROR(DATEVALUE({v}[Value]), BLANK())))'


def sample_query() -> str:
    v = f"'{models.VALUES}'"
    value = f"{v}[Value]"
    sampled = f"SAMPLE({_SAMPLE}, VALUES({value}), {value}, ASC)"
    return (
        f'EVALUATE SUMMARIZECOLUMNS({v}[Table], {v}[Column], FILTER(ALL({v}[Kind]), {v}[Kind] = "text"), FILTER(ALL({value}), LEN({value}) > 0),\n'
        f'    "sample", {dax.joined(sampled, dax.escaped(value, _LIMIT), value)})'
    )


def summarize(
    listed: list[dict],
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
    counts = {r["Table"]: r["Rows"] or 0 for r in rows}
    by_column = {(s["Table"], s["Column"]): s for s in stats}
    kinds: dict[tuple[str, str], dict[str, int]] = {}
    empty: dict[tuple[str, str], int] = {}
    for r in presence or []:
        key = (r["Table"], r["Column"])
        kinds.setdefault(key, {})[r["Kind"]] = r["present"] or 0
        empty[key] = empty.get(key, 0) + (r["empty"] or 0)
    sampled = {(r["Table"], r["Column"]): dax.split_joined(r["sample"]) for r in samples or []}
    hours: dict[str, dict[str, dict[str, int]]] = {}
    for r in times or []:
        if r.get("Hour") is not None:
            hours.setdefault(r["Table"], {}).setdefault(r["Column"], {})[str(int(r["Hour"]))] = int(r["Rows"] or 0)
    newest: dict[str, tuple[str, str]] = {}
    for r in latest or []:
        if r.get("latest") and (r["Table"] not in newest or str(r["latest"]) > newest[r["Table"]][1]):
            newest[r["Table"]] = (r["Column"], str(r["latest"])[:10])
    equal: dict[str, list[dict]] = {}
    for r in pairs or []:
        equal.setdefault(r["Table"], []).append({"column": r["Column"], "other": r["Other"], "equal": int(r["Equal"] or 0), "rows": int(r["Rows"] or 0)})
    profiles = []
    for t in listed:
        name, total = t["Name"], counts.get(t["Name"], 0)
        columns = []
        for c in sorted((s for s in schema if s["Table"] == name), key=lambda s: s["Position"]):
            key = (name, c["Name"])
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
        if name in hours:
            entry["times"] = [{"column": c, "hours": h} for c, h in hours[name].items()]
        if name in equal:
            entry["equal"] = equal[name]
        if name in newest:
            entry["latest_date"], entry["latest_column"] = newest[name][1], newest[name][0]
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
