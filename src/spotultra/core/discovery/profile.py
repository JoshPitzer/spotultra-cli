from datetime import date

from ... import config, datafiles
from .. import dax, library
from . import models, typehints

_C = models.COLUMNS
_A = config.data(*datafiles.LANGUAGES_DAX)["discovery"]["aliases"]
_P = library.exchange_names()["profile_record"]
_T = config.data(*datafiles.LANGUAGES_M)["type_names"]
_NUMERIC = set(_T["numeric"])


def _forms() -> dict:
    return config.data(*datafiles.LANGUAGES_DAX)["discovery"]


def _limits() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["limits"]


def _table(name: str) -> str:
    return _forms()["table"].format(table=name)


def _columns(table: str, *keys: str) -> tuple[str, ...]:
    member = config.data(*datafiles.LANGUAGES_DAX)["references"]["member"]
    return tuple(member.format(table=table, column=_C[k]) for k in keys)


def readable(table: str) -> str:
    [failed] = _columns(table, "failed")
    return _forms()["readable"].format(failed=failed)


def failures_query(table: str) -> str:
    quoted = _table(table)
    [failed] = _columns(quoted, "failed")
    return _forms()["failures"].format(table=quoted, failed=failed)


def stats_query() -> str:
    forms, limits = _forms(), _limits()
    v = _table(models.VALUES)
    item, column, value = _columns(v, "item", "column", "value")
    low, high = (dax.escaped(forms[k].format(value=value), limits["value_chars"]) for k in ("min", "max"))
    counted = forms["counted"].format(value=dax.escaped(value), separator=dax.separator(), table=v)
    return forms["stats"].format(
        item=item,
        column=column,
        readable=readable(v),
        value=value,
        table=v,
        a={k: dax.string(alias) for k, alias in forms["aliases"].items()},
        low=low,
        high=high,
        listed=limits["listed_values"],
        limit=limits["value_chars"],
        joined=dax.joined(forms["values"].format(value=value), counted, value),
    )


def presence_query() -> str:
    v = _table(models.VALUES)
    item, column, kind, value = _columns(v, "item", "column", "kind", "value")
    return _forms()["presence"].format(
        item=item, column=column, kind=kind, readable=readable(v), present=dax.string(_A["present"]), empty=dax.string(_A["empty"]), table=v, value=value
    )


def recency_query() -> str:
    v, t = _table(models.VALUES), _table(models.TIMES)
    item, column, value = _columns(v, "item", "column", "value")
    times_item, times_column = _columns(t, "item", "column")
    return _forms()["recency"].format(
        item=item,
        column=column,
        times=t,
        times_item=times_item,
        times_column=times_column,
        times_readable=readable(t),
        readable=readable(v),
        latest=dax.string(_A["latest"]),
        table=v,
        value=value,
    )


def sample_query() -> str:
    forms, limits = _forms(), _limits()
    v = _table(models.VALUES)
    item, column, kind, value = _columns(v, "item", "column", "kind", "value")
    sampled = forms["sampled"].format(count=limits["sample_values"], value=value)
    return forms["sample"].format(
        item=item,
        column=column,
        readable=readable(v),
        kind=kind,
        text=dax.string(library.spec_keys()["discovery"]["text_kind"]),
        value=value,
        sample=dax.string(_A["sample"]),
        joined=dax.joined(sampled, dax.escaped(value, limits["value_chars"]), value),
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
    limit: int | None = None,
) -> list[dict]:
    item, col = _C["item"], _C["column"]
    found_as = _forms()["aliases"]
    counts = {r[item]: r[_C["rows"]] or 0 for r in rows}
    by_column = {(s[item], s[col]): s for s in stats}
    kinds, empty, sampled, hours, newest, equal = _lookups(presence, samples, times, pairs, latest, item, col)
    profiles = []
    for position, t in listed.items():
        name, total = t[_C["name"]], counts.get(position, 0)
        columns = []
        for c in sorted((s for s in schema if s[item] == position), key=lambda s: s[_C["position"]]):
            column = _column_profile(c, position, total, by_column, found_as, sampled, presence, kinds, empty)
            columns.append(column)
        entry = {_P["name"]: name, _P["rows"]: total, _P["last_modified_utc"]: freshness.get(name), _P["source"]: dict(t), _P["columns"]: columns}
        entry[_P["position"]] = position
        if limit and total >= limit:
            entry[_P["sampled"]] = limit
        if position in hours:
            entry[_P["times"]] = [{_P["column"]: c, _P["hours"]: h} for c, h in hours[position].items()]
        if position in equal:
            entry[_P["equal"]] = equal[position]
        if position in newest:
            entry[_P["latest_date"]], entry[_P["latest_column"]] = newest[position][1], newest[position][0]
        profiles.append(entry)
    return profiles


def _lookups(presence, samples, times, pairs, latest, item, col) -> tuple[dict, dict, dict, dict, dict, dict]:
    kinds: dict[tuple[str, str], dict[str, int]] = {}
    empty: dict[tuple[str, str], int] = {}
    for r in presence or []:
        key = (r[item], r[col])
        kinds.setdefault(key, {})[r[_C["kind"]]] = r[_A["present"]] or 0
        empty[key] = empty.get(key, 0) + (r[_A["empty"]] or 0)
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
    return kinds, empty, sampled, hours, newest, equal


def _column_profile(c, position, total, by_column, found_as, sampled, presence, kinds, empty) -> dict:
    key = (position, c[_C["name"]])
    s = by_column.get(key, {})
    numeric = c[_C["type_name"]] in _NUMERIC
    native = c[_C["type_name"]].replace(_T["suffix"], "")
    hint = ""
    low, high = _single(s.get(found_as["min"])), _single(s.get(found_as["max"]))
    if native in typehints.TEXT_TYPES:
        values, unparsed = sampled.get(key, ([], 0))
        hint = typehints.infer([low, high, *values], unparsed)
    column = {
        _P["name"]: c[_C["name"]],
        _P["type"]: native,
        _P["blank"]: total - (s.get(found_as["nonblank"]) or 0),
        _P["distinct"]: s.get(found_as["distinct"]) or 0,
        _P["min"]: s.get(found_as["nmin"]) if numeric else low,
        _P["max"]: s.get(found_as["nmax"]) if numeric else high,
        _P["minlen"]: s.get(found_as["minlen"]),
        _P["maxlen"]: s.get(found_as["maxlen"]),
        _P["values"]: _listed(s.get(found_as["values"])),
        _P["parses_as"]: hint,
    }
    if presence is not None:
        present = sum(kinds.get(key, {}).values())
        column[_P["null"]] = total - present
        column[_P["empty"]] = empty.get(key, 0)
        if native == _T["any"]:
            column[_P["kinds"]] = typehints.kinds(kinds.get(key, {}))
    return column


def recency(profiles: list[dict], gap_days: int) -> dict | None:
    rows = []
    for t in profiles:
        if t.get(_P["sampled"]) or not t.get(_P["last_modified_utc"]) or not t.get(_P["latest_date"]):
            continue
        written = _date(str(t[_P["last_modified_utc"]]))
        gap = (written - _date(t[_P["latest_date"]])).days if written else None
        rows.append(
            {
                _P["table"]: t[_P["name"]],
                _P["written"]: written.isoformat() if written else None,
                _P["latest"]: t[_P["latest_date"]],
                _P["column"]: t[_P["latest_column"]],
                _P["gap_days"]: gap,
            }
        )
    if not rows:
        return None
    widest = max((r[_P["gap_days"]] for r in rows if r[_P["gap_days"]] is not None), default=0)
    return {_P["threshold_days"]: gap_days, _P["tables"]: rows, _P["decision_needed"]: widest > gap_days}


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
    return [{_P["value"]: value, _P["count"]: int(count)} for value, count in zip(parts[::2], parts[1::2], strict=False)]
