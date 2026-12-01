import json
import unicodedata

from ... import config, datafiles
from .. import library

_QUOTED = set('|\\"')


def _keys() -> dict:
    return library.exchange_names()["profile_record"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["profile"]


def _joins() -> dict:
    return library.exchange_texts()["joins"]


def markdown(title: str, profile: dict, listed_values: int) -> str:
    k, texts, joined = _keys(), _texts(), _joins()["items"]
    lines = [texts["title"].format(title=title), "", texts["legend"].format(listed=listed_values), ""]
    lines += [*profile.get(k["notes"], []), ""] if profile.get(k["notes"]) else []
    lines += [texts["sampled"], ""] if any(t.get(k["sampled"]) is not None for t in profile[k["tables"]]) else []
    if metadata := profile.get("metadata_only"):
        lines += [texts["metadata_heading"], ""]
        for entry in metadata:
            table = entry["table"]
            fields = ", ".join(
                texts["metadata_column"].format(name=cell(c["column_name"]), kind=cell(c.get("data_type") or texts["unknown"])) for c in entry["columns"]
            )
            count = table.get("rows_total")
            lines.append(
                texts["metadata_table"].format(
                    name=cell(table["item"]), rows=count if count is not None else texts["unknown"], columns=fields or texts["unknown"]
                )
            )
        lines.append("")
    lines += _unreadable(profile.get(k["unreadable"]) or [])
    for t in profile[k["tables"]]:
        modified = texts["modified"].format(modified=t[k["last_modified_utc"]]) if t.get(k["last_modified_utc"]) else ""
        sampled = t.get(k["sampled"])
        heading = texts["table_sampled" if sampled is not None else "table"]
        rows = sampled if sampled is not None else t[k["rows"]]
        if t.get("count_kind"):
            heading = texts["protocol_table"]
        lines += [
            heading.format(name=cell(t[k["name"]]), rows=rows if rows is not None else texts["unknown"], kind=t.get("count_kind"), modified=modified),
            "",
            texts["columns_header"],
            texts["columns_rule"],
        ]
        lines += [_row(c) for c in t[k["columns"]]]
        if t.get(k["times"]):
            times = joined.join(texts["time"].format(column=cell(x[k["column"]]), hours=_hours(x[k["hours"]])) for x in t[k["times"]])
            lines.append(texts["times"].format(columns=times))
        matching = [e for e in t.get(k["equal"]) or [] if e[k["equal"]]]
        if matching:
            pairs = joined.join(
                texts["equal_pair"].format(column=cell(e[k["column"]]), other=cell(e[k["other"]]), equal=e[k["equal"]], rows=e[k["rows"]]) for e in matching
            )
            lines.append(texts["equal"].format(columns=pairs))
        lines.append("")
    if profile.get(k["recency"]):
        lines += _recency(profile[k["recency"]])
    if profile.get(k["joins"]):
        lines += [texts["joins_heading"], ""]
        for j in profile[k["joins"]]:
            form = "join"
            if k["sparse"] in j:
                form = "join_coverage_unknown" if j[k["sparse"]] is None else "join_sparse"
            lines.append(texts[form].format(source=cell(j[k["from"]]), target=cell(j[k["to"]]), coverage=j.get(k["sparse"])))
        lines.append("")
    return "\n".join(lines)


def _unreadable(found: list[dict]) -> list[str]:
    if not found:
        return []
    keys, texts = library.exchange_names()["profile_record"], library.exchange_texts()["refusals"]
    listed = [texts["discover_unreadable_line"].format(name=cell(u[keys["name"]]), error=cell(failed(u))) for u in found]
    return [texts["discover_unreadable_heading"], "", *listed, ""]


def failed(unreadable: dict) -> str:
    keys, texts = library.exchange_names()["profile_record"], library.exchange_texts()
    shown = [texts["refusals"]["discover_failed"].format(contribution=f[keys["contribution"]], error=f[keys["message"]]) for f in unreadable[keys["failed"]]]
    return texts["joins"]["items"].join(shown)


def _recency(recency: dict) -> list[str]:
    k, texts = _keys(), _texts()
    lines = [texts["recency_heading"], "", texts["recency_header"], texts["recency_rule"]]
    lines += [
        texts["recency_row"].format(
            table=cell(r[k["table"]]), written=r[k["written"]], latest=r[k["latest"]], column=cell(r[k["column"]]), gap=r[k["gap_days"]]
        )
        for r in recency[k["tables"]]
    ]
    return [*lines, ""]


def to_json(profile: dict) -> str:
    return json.dumps(profile, indent=library.exchange_names()["output"]["json_indent"], default=str)


def cell(value, special: set[str] = _QUOTED) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = "" if value is None else str(value)
    plain = text == text.strip() and not any(ch in special or unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in text)
    if plain:
        return text
    quoted = json.dumps(text, ensure_ascii=False)
    return quoted.replace("|", "\\u007c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\u0085", "\\u0085")


def _row(c: dict) -> str:
    k = _keys()
    distinct = c.get(k["distinct"])
    if distinct is None:
        distinct = _texts()["unknown"]
    elif c.get("distinct_exact") is False:
        distinct = _texts()["estimated_distinct"].format(count=distinct)
    return _texts()["column_row"].format(
        name=cell(c[k["name"]]),
        type=cell(c.get("native_type", c[k["type"]])),
        null=_texts()["unknown"] if "native_type" in c else c.get(k["null"], c.get(k["blank"])) or 0,
        empty=_texts()["unknown"] if "native_type" in c else c.get(k["empty"]) or 0,
        distinct=distinct,
        min=cell(c.get(k["min"])),
        max=cell(c.get(k["max"])),
        minlen=c.get(k["minlen"]),
        maxlen=c.get(k["maxlen"]),
        parses=_joins()["items"].join(x for x in (c.get(k["parses_as"]), c.get(k["kinds"])) if x),
        values=_values(c.get(k["values"])),
    )


def _values(listed) -> str:
    if not isinstance(listed, list):
        return cell(listed)
    k, texts = _keys(), _texts()
    special = _QUOTED | set(texts["listing_marks"])
    return _joins()["list"].join(texts["value"].format(value=cell(entry[k["value"]], special), count=entry[k["count"]]) for entry in listed)


def _hours(hours: dict) -> str:
    texts = _texts()
    present = sorted(int(h) for h in hours)
    total = sum(hours.values())
    if present == [0]:
        return texts["date_only"].format(total=total)
    span = texts["hours"].format(first=present[0], last=present[-1])
    if len(present) < present[-1] - present[0] + 1:
        span += texts["distinct"].format(count=len(present))
    midnight = hours.get("0", 0)
    return texts["span"].format(span=span, total=total) + (texts["midnight"].format(count=midnight) if midnight and len(present) > 1 else texts["close"])
