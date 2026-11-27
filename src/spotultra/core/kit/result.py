from collections import Counter

from ... import config, datafiles
from .. import library
from . import names


def _keys() -> tuple[dict, dict, dict]:
    return names.route()["result"], library.exchange_names()["profile_record"], names.messages()["profile"]


def _statuses() -> dict:
    return names.kit_settings()["statuses"]


def tables(result: dict, status: str | None = None) -> list[dict]:
    keys = _keys()[0]
    found = result.get(keys["tables"]) or []
    return [t for t in found if status is None or t.get(keys["table"]["status"]) == _statuses()[status]]


def plan(result: dict) -> tuple[list[str], int]:
    keys, _, texts = _keys()
    t = keys["table"]
    lines = [
        texts["plan_line"].format(
            item=row[t["item"]],
            format=row[t["format"]],
            status=row[t["status"]],
            size=row.get(t["size_bytes"]),
            scan=row.get(t["est_scan_bytes"]),
            strategy=row.get(t["strategy"]),
            note=row.get(t["plan_note"]) or row.get(t["error"]) or "",
        )
        for row in tables(result)
    ]
    planned = (_statuses()["planned"], _statuses()["ok"])
    return lines, sum(row.get(t["est_scan_bytes"]) or 0 for row in tables(result) if row.get(t["status"]) in planned)


def formats(result: dict) -> dict:
    keys = _keys()[0]["table"]
    record, dataset = library.exchange_names()["connection_record"], library.exchange_names()["probe_dataset"]
    found = [t for t in tables(result) if t.get(keys["format"])]
    counts = Counter(t[keys["format"]] for t in found)
    return {
        record["entries"]: len(tables(result)),
        record["datasets"]: [{dataset["name"]: t[keys["item"]], dataset["format"]: t[keys["format"]]} for t in found],
        record["formats"]: dict(counts),
        record["format"]: counts.most_common(1)[0][0] if counts else None,
        record["mixed"]: len(counts) > 1,
    }


def stored(result: dict) -> dict | None:
    return result.get(_keys()[0]["stored"])


def attempt(result: dict) -> dict | None:
    return (stored(result) or {}).get(_keys()[0]["attempt"])


def skipped(result: dict) -> list[str]:
    return result.get(_keys()[0]["skipped"]) or []


def index_error(result: dict) -> str | None:
    return result.get(_keys()[0]["index_error"])


def recorded(profile: dict) -> str | None:
    found = profile.get(library.exchange_names()["connection_record"]["status"])
    return found if found and found != _statuses()["ok"] else None


def status(result: dict) -> str:
    return result[_keys()[0]["status"]]


def partial(result: dict) -> bool:
    return status(result) != _statuses()["ok"]


def _values(result: dict) -> dict[tuple, list[list]]:
    v = _keys()[0]["value"]
    found: dict[tuple, list[list]] = {}
    for row in result.get(_keys()[0]["values"]) or []:
        found.setdefault((row[v["source"]], row[v["column"]]), []).append([row[v["value"]], row[v["count"]]])
    return found


def profile(result: dict, item_key: str) -> dict:
    keys, p, texts = _keys()
    t, statuses = keys["table"], _statuses()
    items = {row[t["source"]]: row[t["item"]] for row in tables(result)}
    columns: dict[str, list[dict]] = {}
    for c in result.get(keys["columns"]) or []:
        columns.setdefault(c[keys["column"]["source"]], []).append(c)
    listed = _values(result)
    notes = [texts["partial"].format(status=status(result), failed=len(tables(result, "failed")), tables=len(tables(result)))] if partial(result) else []
    unreadable, profiled = [], []
    for row in tables(result):
        if row[t["status"]] == statuses["failed"]:
            failure = {p["contribution"]: texts["contribution"], p["message"]: row.get(t["error"])}
            unreadable.append({p["name"]: row[t["item"]], p["failed"]: [failure]})
            continue
        if row[t["status"]] != statuses["ok"]:
            notes.append(texts["not_profiled"].format(item=row[t["item"]], status=row[t["status"]], note=row.get(t["plan_note"]) or ""))
            continue
        profiled.append(_table(row, columns.get(row[t["source"]], []), listed, len(profiled) + 1, item_key))
    notes += _key_notes(result, items)
    return {p["notes"]: notes, p["tables"]: profiled, p["joins"]: [], p["unreadable"]: unreadable}


def _table(row: dict, found: list[dict], listed: dict[tuple, list[list]], position: int, item_key: str) -> dict:
    keys, p, _ = _keys()
    t = keys["table"]
    rows = row.get(t["rows_total"]) if row.get(t["rows_total"]) is not None else row.get(t["rows_profiled"])
    entry = {
        p["name"]: row[t["item"]],
        p["rows"]: rows or 0,
        p["last_modified_utc"]: None,
        p["source"]: {item_key: row[t["item"]]},
        p["columns"]: [_column(c, listed) for c in sorted(found, key=lambda c: c[keys["column"]["ordinal"]])],
        p["position"]: position,
    }
    if row.get(t["sampled"]):
        entry[p["sampled"]] = row.get(t["rows_profiled"])
    return entry


def _column(c: dict, values: dict[tuple, list[list]]) -> dict:
    keys, p, _ = _keys()
    k = keys["column"]
    nulls, empty = c.get(k["nulls"]) or 0, c.get(k["blank"]) or 0
    numeric = c.get(k["type_class"]) == keys["numeric_class"]
    listed = values.get((c[k["source"]], c[k["name"]]))
    listed = listed if listed and len(listed) == (c.get(k["distinct"]) or 0) else None
    return {
        p["name"]: c[k["name"]],
        p["type"]: native(c.get(k["type"])),
        p["blank"]: nulls + empty,
        p["distinct"]: c.get(k["distinct"]) or 0,
        p["min"]: _number(c.get(k["min"])) if numeric else c.get(k["min"]),
        p["max"]: _number(c.get(k["max"])) if numeric else c.get(k["max"]),
        p["minlen"]: c.get(k["min_length"]),
        p["maxlen"]: c.get(k["max_length"]),
        p["values"]: [{p["value"]: value, p["count"]: count} for value, count in listed] if listed else None,
        p["parses_as"]: "",
        p["null"]: nulls,
        p["empty"]: empty,
    }


def native(data_type: str | None) -> str:
    types = names.route()["types"]
    text = str(data_type or "").lower()
    return next((name for prefix, name in types["by_prefix"] if text.startswith(prefix)), types["default"])


def _number(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


def _key_notes(result: dict, items: dict) -> list[str]:
    keys, _, texts = _keys()
    k, t = keys["key"], keys["table"]
    rows = {row[t["source"]]: row.get(t["rows_profiled"]) for row in tables(result)}
    return [
        texts["key"].format(item=items.get(row[k["source"]], row[k["source"]]), columns=row[k["columns"]], rows=rows.get(row[k["source"]]))
        for row in result.get(keys["keys"]) or []
        if unique(row, rows.get(row[k["source"]]))
    ]


def _difference(row: dict, whole: str, part: str) -> int | None:
    j = _keys()[0]["join"]
    held, taken = row.get(j[whole]), row.get(j[part])
    return None if held is None or taken is None else held - taken


def orphan_rows(row: dict) -> int | None:
    return _difference(row, "with_key", "matched")


def unmatched_keys(row: dict) -> int | None:
    return _difference(row, "from_keys", "referenced")


def coverage(row: dict) -> float | None:
    j = _keys()[0]["join"]
    referenced, keys = row.get(j["referenced"]), row.get(j["to_keys"])
    return None if referenced is None or not keys else round(referenced / keys, names.kit_settings()["rounding"]["rate"])


def unique(row: dict, rows: int | None) -> bool | None:
    distinct = row.get(_keys()[0]["key"]["distinct"])
    return None if distinct is None or rows is None else distinct == rows


def joins(result: dict) -> list[tuple[dict, bool, str, int, float]]:
    keys, p, texts = _keys()
    j, separator, t = keys["join"], keys["list_separator"], keys["table"]
    items = {row[t["source"]]: row[t["item"]] for row in tables(result)}
    member = config.data(*datafiles.LANGUAGES_DAX)["references"]["member"]
    found = []
    for row in result.get(keys["joins"]) or []:
        if row.get(j["matched"]) is None:
            continue
        frm, to = items.get(row[j["from"]], row[j["from"]]), items.get(row[j["to"]], row[j["to"]])
        shown = {
            "source": texts["link"].format(table=frm, columns=row[j["from_columns"]]),
            "target": texts["link"].format(table=to, columns=row[j["to_columns"]]),
            "matched": row[j["matched"]],
            "with_key": row.get(j["with_key"]),
            "unmatched": unmatched_keys(row),
            "orphans": orphan_rows(row),
            "coverage": coverage(row),
        }
        whole = not unmatched_keys(row) and separator not in str(row[j["from_columns"]]) and not row.get(j["type_mismatch"])
        link = {p["from"]: member.format(table=frm, column=row[j["from_columns"]]), p["to"]: member.format(table=to, column=row[j["to_columns"]])}
        found.append((link, whole, texts["join_whole" if whole else "join_orphans"].format(**shown), row[j["matched"]], coverage(row) or 0))
    return found
