import datetime
import re


def kit_data(name):
    return KIT_DATA[name]


def settings():
    return kit_data("settings")


def message(key, **values):
    return kit_data("messages")[key].format(**values)


def fill(template, values):
    return template.format_map(values)


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime(settings()["time_format"])


def as_text(value, limit="value"):
    if value is None:
        return None
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        value = value.isoformat()
    value = str(value)
    size = settings()["text_limits"][limit]
    return value if len(value) <= size else value[: size - 1] + settings()["truncation_mark"]


def as_int(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip().lstrip(settings()["strip_chars"])
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            try:
                return int(float(value))
            except ValueError:
                return None
    if isinstance(value, float) and value != value:
        return None
    return int(value)


def as_float(value):
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return None if value != value or value in (float("inf"), float("-inf")) else value


def safe_name(name):
    rule = settings()["safe_name"]
    n = re.sub(rule["pattern"], rule["replacement"], name).lower()
    return n if n and not n[0].isdigit() else rule["prefix"] + n


def key_like(name):
    return bool(re.search(settings()["key_name_pattern"], name, re.I))


def fmt_bytes(n):
    form = settings()["byte_format"]
    if n is None:
        return form["unknown"]
    units, base = settings()["byte_units"], settings()["byte_base"]
    value = float(n)
    for i, unit in enumerate(units):
        if value < base or i == len(units) - 1:
            return (form["whole"] if i == 0 else form["fraction"]).format(value=value, unit=unit)
        value /= base


def percent(part, whole, digits):
    return round(settings()["percent"] * part / whole, settings()["rounding"][digits])


def ceil_count(count, fraction):
    scale = 10 ** settings()["rounding"]["fraction"]
    return -(-int(count * fraction * scale) // scale)


def join_notes(*parts):
    return settings()["note_separator"].join(p for p in parts if p) or None


def quote(text, spec):
    for old, new in spec["escape"]:
        text = text.replace(old, new)
    return fill(spec["template"], {"text": text})


def type_class(data_type, rules):
    t = str(data_type or "").lower().strip()
    for name in rules["order"]:
        r = rules["classes"].get(name) or {}
        if (
            t in r.get("names", [])
            or t.startswith(tuple(r.get("prefixes", [])))
            or t.endswith(tuple(r.get("suffixes", [])))
            or any(x in t for x in r.get("contains", []))
        ):
            return name
    return rules["default"]


def error_text(e):
    return as_text(settings()["error_format"].format(kind=type(e).__name__, text=e), "error")


def as_bool(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in settings()["true_texts"]:
        return True
    if text in settings()["false_texts"]:
        return False
    return None


def chunks(items, *limits):
    size = min([x for x in limits if x] or [max(len(items), 1)])
    return [items[i : i + size] for i in range(0, len(items), size)]


def count_by(items, key):
    out = {}
    for x in items:
        out[x[key]] = out.get(x[key], 0) + 1
    return out
