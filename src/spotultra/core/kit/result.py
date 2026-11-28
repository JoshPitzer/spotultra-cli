from collections import Counter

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
            size=row[t["size_bytes"]] if row.get(t["size_bytes"]) is not None else texts["unknown_size"],
            scan=row[t["est_scan_bytes"]] if row.get(t["est_scan_bytes"]) is not None else texts["unknown_size"],
            strategy=row.get(t["strategy"]),
            note=row.get(t["plan_note"]) or row.get(t["error"]) or "",
        )
        for row in tables(result)
    ]
    planned = (_statuses()["planned"], _statuses()["ok"])
    return lines, sum(row.get(t["est_scan_bytes"]) or 0 for row in tables(result) if row.get(t["status"]) in planned)


def source_plan(result: dict) -> tuple[list[str], int | None, list[str], int, int, int]:
    keys, _, texts = _keys()
    j, lines = keys["join"], plan(result)[0]
    measure = result.get(keys["measure_pass"]) or {}
    kinds = [texts["plan_kind"].format(count=count, kind=kind) for kind, count in sorted((measure.get(keys["by_kind"]) or {}).items())]
    origin, outcome = names.kit_settings()["relationships"]["origins"]["suggested"], names.kit_settings()["relationships"]["outcomes"]["planned"]
    checks = [row for row in result.get(keys["joins"]) or [] if row.get(j["origin"]) == origin and row.get(j["outcome"]) == outcome]
    scan = sum(row.get(j["est_scan_bytes"]) or 0 for row in checks)
    return lines, measure.get(keys["est_scan_bytes"]), kinds, measure.get(keys["top_values_at_most"]) or 0, len(checks), scan


def belongs(result: dict | None, kit_run: str, request_file: str) -> bool:
    keys = _keys()[0]
    return bool(result) and result.get(keys["run_id"]) == kit_run and result.get(keys["request_file"]) == request_file


def progress(result: dict) -> tuple[bool, int]:
    keys = _keys()[0]
    asked = result.get(keys["questions"]) or {}
    return result.get(keys["stage"]) == keys["done"] or stored(result) is not None, asked.get(keys["answered"]) or 0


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


def profile(result: dict, item_key: str, planned: bool = False) -> dict:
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
        if row[t["status"]] != statuses["ok"] and not (planned and row[t["status"]] == statuses["planned"]):
            notes.append(texts["not_profiled"].format(item=row[t["item"]], status=row[t["status"]], note=row.get(t["plan_note"]) or ""))
            continue
        profiled.append(_table(row, columns.get(row[t["source"]], []), listed, len(profiled) + 1, item_key, planned))
    notes += _key_notes(result, items)
    return {p["notes"]: notes, p["tables"]: profiled, p["joins"]: [], p["unreadable"]: unreadable}


def _table(row: dict, found: list[dict], listed: dict[tuple, list[list]], position: int, item_key: str, planned: bool) -> dict:
    keys, p, _ = _keys()
    t = keys["table"]
    rows = row.get(t["rows_total"]) if row.get(t["rows_total"]) is not None else row.get(t["rows_profiled"])
    entry = {
        p["name"]: row[t["item"]],
        p["rows"]: rows or 0,
        p["last_modified_utc"]: None,
        p["source"]: {item_key: row[t["item"]], **{key: row[field] for key, field in keys["item_source"].items() if row.get(field) is not None}},
        p["columns"]: [_column(c, listed, planned) for c in sorted(found, key=lambda c: c[keys["column"]["ordinal"]])],
        p["position"]: position,
    }
    if row.get(t["sampled"]):
        entry[p["sampled"]] = row.get(t["rows_profiled"])
    return entry


def _column(c: dict, values: dict[tuple, list[list]], planned: bool) -> dict:
    keys, p, _ = _keys()
    k = keys["column"]
    nulls, empty = c.get(k["nulls"]) or 0, c.get(k["blank"]) or 0
    numeric = c.get(k["type_class"]) == keys["numeric_class"]
    listed = values.get((c[k["source"]], c[k["name"]]))
    listed = listed if listed and len(listed) == (c.get(k["distinct"]) or 0) else None
    return {
        p["name"]: c[k["name"]],
        p["type"]: native(c.get(k["type"]), c.get(k["type_class"])),
        p["blank"]: nulls + empty,
        p["distinct"]: c.get(k["distinct"]) if planned else c.get(k["distinct"]) or 0,
        p["min"]: _number(c.get(k["min"])) if numeric else c.get(k["min"]),
        p["max"]: _number(c.get(k["max"])) if numeric else c.get(k["max"]),
        p["minlen"]: c.get(k["min_length"]),
        p["maxlen"]: c.get(k["max_length"]),
        p["values"]: [{p["value"]: value, p["count"]: count} for value, count in listed] if listed else None,
        p["parses_as"]: "",
        p["null"]: nulls,
        p["empty"]: empty,
    }


def native(data_type: str | None, type_class: str | None = None) -> str:
    types = names.route()["types"]
    text = str(data_type or "").lower()
    return next((name for prefix, name in types["by_prefix"] if text.startswith(prefix)), types["by_class"].get(type_class, types["default"]))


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
        texts["declared_key"].format(item=items.get(row[k["source"]], row[k["source"]]), columns=row[k["columns"]], kind=row[k["kind"]])
        if row.get(k["kind"])
        else texts["key"].format(item=items.get(row[k["source"]], row[k["source"]]), columns=row[k["columns"]], rows=rows.get(row[k["source"]]))
        for row in result.get(keys["keys"]) or []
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


def _ends(row: dict, items: dict) -> tuple[dict, dict]:
    keys, _, texts = _keys()
    j = keys["join"]
    frm, to = items.get(row[j["from"]], row[j["from"]]), items.get(row[j["to"]], row[j["to"]])
    shown = {
        "source": texts["link"].format(table=frm, columns=row[j["from_columns"]]),
        "target": texts["link"].format(table=to, columns=row[j["to_columns"]]),
    }
    return library.profile_link((frm, row[j["from_columns"]]), (to, row[j["to_columns"]])), shown


def _items(result: dict) -> dict:
    t = _keys()[0]["table"]
    return {row[t["source"]]: row[t["item"]] for row in tables(result)}


def _outcome(row: dict, outcome: str) -> bool:
    return row.get(_keys()[0]["join"]["outcome"]) == names.kit_settings()["relationships"]["outcomes"][outcome]


def single_column(row: dict) -> bool:
    keys = _keys()[0]
    j = keys["join"]
    known = row.get(j["single_column"])
    if known is not None:
        return known
    return all(keys["list_separator"] not in str(row[j[end]]) for end in ("from_columns", "to_columns"))


def joins(result: dict) -> list[tuple[dict, bool, str, int, float]]:
    keys, _, texts = _keys()
    j, items = keys["join"], _items(result)
    found = []
    for row in result.get(keys["joins"]) or []:
        if row.get(j["matched"]) is None or (row.get(j["outcome"]) and not _outcome(row, "checked")):
            continue
        link, shown = _ends(row, items)
        shown.update(
            matched=row[j["matched"]], with_key=row.get(j["with_key"]), unmatched=unmatched_keys(row), orphans=orphan_rows(row), coverage=coverage(row)
        )
        repeated = row.get(j["to_duplicates"])
        whole = not unmatched_keys(row) and not orphan_rows(row) and single_column(row) and not row.get(j["type_mismatch"])
        text = texts["join_whole" if whole else "join_orphans" if unmatched_keys(row) is not None else "join_orphan_rows"].format(**shown)
        line = texts["join_many"].format(line=text, duplicates=repeated) if repeated else text
        found.append((link, whole and not repeated, line, row[j["matched"]], coverage(row) or 0))
    return found


def enforced(result: dict) -> list[tuple[dict | None, str]]:
    keys, _, texts = _keys()
    items = _items(result)
    found = []
    for row in result.get(keys["joins"]) or []:
        if _outcome(row, "enforced"):
            link, shown = _ends(row, items)
            found.append((link if single_column(row) else None, texts["rel_enforced"].format(**shown)))
    return found


def unchecked(result: dict) -> list[str]:
    keys, _, texts = _keys()
    j, items = keys["join"], _items(result)
    rows = [row for row in result.get(keys["joins"]) or [] if not _outcome(row, "enforced") and (row.get(j["matched"]) is None or not _outcome(row, "checked"))]
    return [texts["join_unchecked"].format(**_ends(row, items)[1], outcome=row.get(j["outcome"]), note=row.get(j["note"]) or "").strip() for row in rows]


def declared_keys(result: dict) -> set:
    keys = names.route()["result"]
    k = keys["key"]
    return {(row[k["source"]], str(row[k["columns"]])) for row in result.get(keys["keys"]) or []}


def declared_joins(result: dict) -> list:
    keys = names.route()["result"]
    j, origins = keys["join"], names.kit_settings()["relationships"]["origins"]
    return [
        (row[j["from"]], str(row[j["from_columns"]]), row[j["to"]], str(row[j["to_columns"]]), single_column(row))
        for row in result.get(keys["joins"]) or []
        if row.get(j["origin"]) == origins["declared"]
    ]


def protocol_profile(result: dict) -> dict:
    keys, p, _ = _keys()
    summary = profile(result, library.spec_keys()["discovery"]["columns"]["name"])
    raw = {row["item"]: row for row in tables(result)}
    fields = {(row["source"], row["column_name"]): row for row in result.get(keys["columns"], [])}
    for table in summary[p["tables"]]:
        row = raw[table[p["name"]]]
        table[p["rows"]] = row["rows_total"]
        table["count_kind"] = row["strategy"] if row["rows_total"] is not None else "unavailable"
        table["count_supported"] = row["strategy"] != "unavailable"
        table["projection"] = row["plan_note"]
        for column in table[p["columns"]]:
            column["native_type"] = fields[row["source"], column[p["name"]]]["data_type"]
            for key in ("blank", "distinct", "null", "empty"):
                column[p[key]] = None
    summary[p["notes"]].extend(dict.fromkeys(row["plan_note"] for row in raw.values()))
    if result.get("protocol_error"):
        summary[p["notes"]].append(result["protocol_error"])
    return summary
