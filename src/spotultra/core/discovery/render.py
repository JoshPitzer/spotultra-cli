import json
import unicodedata

from ... import config, datafiles
from .. import library

_QUOTED = set('|\\"')


def _keys() -> dict:
    return library.exchange_names()["profile_record"]


def _limits() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["limits"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["profile"]


def _joins() -> dict:
    return library.exchange_texts()["joins"]


def markdown(title: str, profile: dict) -> str:
    k, texts, joined = _keys(), _texts(), _joins()["items"]
    lines = [texts["title"].format(title=title), "", texts["legend"].format(listed=_limits()["listed_values"]), ""]
    lines += [*profile.get(k["notes"], []), ""] if profile.get(k["notes"]) else []
    lines += [texts["sampled"], ""] if any(t.get(k["sampled"]) for t in profile[k["tables"]]) else []
    lines += _unreadable(profile.get(k["unreadable"]) or [])
    for t in profile[k["tables"]]:
        modified = texts["modified"].format(modified=t[k["last_modified_utc"]]) if t.get(k["last_modified_utc"]) else ""
        heading = texts["table_sampled" if t.get(k["sampled"]) else "table"]
        if t.get("count_kind"):
            heading = texts["protocol_table"]
        lines += [
            heading.format(
                name=cell(t[k["name"]]), rows=t[k["rows"]] if t[k["rows"]] is not None else texts["unknown"], kind=t.get("count_kind"), modified=modified
            ),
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
        lines += [
            texts["join_sparse" if k["sparse"] in j else "join"].format(source=cell(j[k["from"]]), target=cell(j[k["to"]]), coverage=j.get(k["sparse"]))
            for j in profile[k["joins"]]
        ] + [""]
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
    if recency[k["decision_needed"]]:
        lines.append(texts["snapshot"].format(threshold=recency[k["threshold_days"]]))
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
    return _texts()["column_row"].format(
        name=cell(c[k["name"]]),
        type=cell(c.get("native_type", c[k["type"]])),
        null=_texts()["unknown"] if "native_type" in c else c.get(k["null"], c.get(k["blank"])) or 0,
        empty=_texts()["unknown"] if "native_type" in c else c.get(k["empty"]) or 0,
        distinct=_texts()["unknown"] if "native_type" in c and c.get(k["distinct"]) is None else c.get(k["distinct"]),
        min=_cut(cell(c.get(k["min"]))),
        max=_cut(cell(c.get(k["max"]))),
        minlen=c.get(k["minlen"]),
        maxlen=c.get(k["maxlen"]),
        parses=_joins()["items"].join(x for x in (c.get(k["parses_as"]), c.get(k["kinds"])) if x),
        values=_values(c.get(k["values"])),
    )


def _values(listed, limit: int | None = None) -> str:
    limit = _limits()["values_chars"] if limit is None else limit
    if not isinstance(listed, list):
        return _cut(cell(listed), limit)
    k, texts, separator = _keys(), _texts(), _joins()["list"]
    special = _QUOTED | set(texts["listing_marks"])
    shown = []
    for v in listed:
        entry = texts["value"].format(value=cell(v[k["value"]], special), count=v[k["count"]])
        if shown and len(separator.join([*shown, entry])) > limit:
            return separator.join(shown) + texts["more"].format(count=len(listed) - len(shown))
        shown.append(entry)
    return separator.join(shown)


def _cut(text: str, limit: int | None = None) -> str:
    limit = _limits()["cell_chars"] if limit is None else limit
    return text if len(text) <= limit else text[: limit - 1] + _texts()["cut"]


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
