import json
import unicodedata

from .. import library

_QUOTED = set('|\\"')
_LISTED = _QUOTED | set(",()")


def markdown(title: str, profile: dict) -> str:
    lines = [
        f"# Source profile: {title}",
        "",
        "type = native source type. Text profile: null and empty apart, len = min-max length, values when 15 or fewer. "
        "parses as (Text/Any): sample share and `format:`; Any adds value kinds. Quoted = JSON string; … = cut, exact in profile.json. "
        "Time of day: hours present in each datetime column (00:00 on every row means date only). Equal columns: datetime columns equal row by row.",
        "",
    ]
    lines += [*profile.get("notes", []), ""] if profile.get("notes") else []
    lines += _unreadable(profile.get(library.exchange_names()["profile_record"]["unreadable"]) or [])
    for t in profile["tables"]:
        modified = f", last modified {t['last_modified_utc']} UTC" if t.get("last_modified_utc") else ""
        lines += [
            f"## {cell(t['name'])} ({t['rows']:,} rows{modified})",
            "",
            "| column | type | null | empty | distinct | min | max | len | parses as | values |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        lines += [_row(c) for c in t["columns"]]
        if t.get("times"):
            lines.append("Time of day: " + "; ".join(f"{cell(x['column'])} {_hours(x['hours'])}" for x in t["times"]))
        matching = [e for e in t.get("equal") or [] if e["equal"]]
        if matching:
            lines.append("Equal columns: " + "; ".join(f"{cell(e['column'])} = {cell(e['other'])} on {e['equal']:,} of {e['rows']:,} rows" for e in matching))
        lines.append("")
    if profile.get("recency"):
        lines += _recency(profile["recency"])
    if profile.get("joins"):
        lines += ["## Join candidates (every non-blank value exists in a unique column)", ""]
        lines += [f"- {cell(j['from'])} -> {cell(j['to'])}" for j in profile["joins"]] + [""]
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
    lines = [
        "## Data recency (file write date against the latest date value in the data)",
        "",
        "| table | files written | latest data date | column | gap (days) |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {cell(r['table'])} | {r['written']} | {r['latest']} | {cell(r['column'])} | {r['gap_days']} |" for r in recency["tables"]]
    if recency["decision_needed"]:
        lines.append(
            f"The files were written more than {recency['threshold_days']} days after the latest data value, so the data is a snapshot older than the load: "
            "the as-of date is a requirement decision, not a fact in the data. Say which one you anchor to, and why."
        )
    return [*lines, ""]


def to_json(profile: dict) -> str:
    return json.dumps(profile, indent=1, default=str)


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
    return (
        f"| {cell(c['name'])} | {c['type']} | {c.get('null', c.get('blank')) or 0} | {c.get('empty') or 0} | {c.get('distinct')} "
        f"| {_cut(cell(c.get('min')))} | {_cut(cell(c.get('max')))} | {c.get('minlen')}-{c.get('maxlen')} "
        f"| {'; '.join(x for x in (c.get('parses_as'), c.get('kinds')) if x)} | {_values(c.get('values'))} |"
    )


def _values(listed, limit: int = 120) -> str:
    if not isinstance(listed, list):
        return _cut(cell(listed), limit)
    shown = []
    for v in listed:
        entry = f"{cell(v['value'], _LISTED)} ({v['count']})"
        if shown and len(", ".join([*shown, entry])) > limit:
            return ", ".join(shown) + f", … +{len(listed) - len(shown)} more"
        shown.append(entry)
    return ", ".join(shown)


def _cut(text: str, limit: int = 32) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _hours(hours: dict) -> str:
    present = sorted(int(h) for h in hours)
    total = sum(hours.values())
    if present == [0]:
        return f"00:00 on every row (date only, {total:,} rows)"
    span = f"hours {present[0]:02d}-{present[-1]:02d}"
    if len(present) < present[-1] - present[0] + 1:
        span += f", {len(present)} distinct"
    midnight = hours.get("0", 0)
    return f"{span} ({total:,} rows" + (f", {midnight:,} at 00:00)" if midnight and len(present) > 1 else ")")
