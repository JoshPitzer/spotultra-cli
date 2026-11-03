import re
from datetime import date

TEXT_TYPES = {"Text", "Any"}
_INTEGER = re.compile(r"^[+-]?\d+$")
_DECIMAL_POINT = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)?\.\d+$|^[+-]?\d{1,3}(?:,\d{3})+$")
_DECIMAL_COMMA = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+),\d+$")
_BOOLEAN = {"true", "false", "yes", "no", "y", "n"}
_TIME = r"(?P<time>[T ](?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?P<frac>\.\d+)?)?)?(?P<zone>Z|[+-]\d{2}:?\d{2})?"
_YMD = re.compile(r"^(?P<y>\d{4})(?P<sep>[-/.])(?P<a>\d{1,2})(?P=sep)(?P<b>\d{1,2})" + _TIME + "$")
_XYY = re.compile(r"^(?P<a>\d{1,2})(?P<sep>[-/.])(?P<b>\d{1,2})(?P=sep)(?P<y>\d{4}|\d{2})" + _TIME + "$")
_COMPACT = re.compile(r"^(?P<y>\d{4})(?P<a>\d{2})(?P<b>\d{2})$")


def _valid(y: int, m: int, d: int) -> bool:
    try:
        date(y if y > 99 else 2000 + y, m, d)
        return True
    except ValueError:
        return False


def _time_format(match: re.Match) -> str:
    if not match.group("time"):
        return ""
    sep = "'T'" if match.group("time")[0] == "T" else " "
    hours = "HH" if len(match.group("h")) == 2 else "H"
    seconds = ":ss" + ("." + "f" * (len(match.group("frac")) - 1) if match.group("frac") else "") if match.group("s") else ""
    return f"{sep}{hours}:mm{seconds}"


def _date_kind(match: re.Match) -> str:
    if match.group("zone"):
        return "datetimezone"
    return "datetime" if match.group("time") else "date"


def _classify(value: str) -> list[tuple[str, str]]:
    text = value.strip()
    if text.lower() in _BOOLEAN:
        return [("boolean", "")]
    if _INTEGER.match(text):
        if re.match(r"^[+-]?0\d", text):
            return [("text", "leading zeros")]
        out = [("integer", "")]
        compact = _COMPACT.match(text)
        if compact and _valid(int(compact["y"]), int(compact["a"]), int(compact["b"])):
            out.append(("date", "yyyyMMdd"))
        return out
    if _DECIMAL_POINT.match(text):
        return [("decimal", "")]
    if _DECIMAL_COMMA.match(text):
        return [("decimal", "comma decimal")]
    ymd = _YMD.match(text)
    if ymd and _valid(int(ymd["y"]), int(ymd["a"]), int(ymd["b"])):
        sep = ymd["sep"]
        zone = "zzz" if ymd["zone"] else ""
        return [(_date_kind(ymd), f"yyyy{sep}MM{sep}dd{_time_format(ymd)}{zone}")]
    xyy = _XYY.match(text)
    if xyy:
        a, b, y, sep = int(xyy["a"]), int(xyy["b"]), int(xyy["y"]), xyy["sep"]
        years = "yyyy" if len(xyy["y"]) == 4 else "yy"
        tail = _time_format(xyy) + ("zzz" if xyy["zone"] else "")
        out = []
        if _valid(y, b, a):
            out.append((_date_kind(xyy), f"dd{sep}MM{sep}{years}{tail}"))
        if _valid(y, a, b):
            out.append((_date_kind(xyy), f"MM{sep}dd{sep}{years}{tail}"))
        return out
    return []


def infer(values: list[str], unparsed: int = 0) -> str:
    sample = [v for v in dict.fromkeys(v for v in values if v not in (None, "")) if str(v).strip()]
    if not sample:
        return ""
    total = len(sample) + unparsed
    counts: dict[tuple[str, str], int] = {}
    for v in sample:
        for candidate in dict.fromkeys(_classify(str(v))):
            counts[candidate] = counts.get(candidate, 0) + 1
    if not counts:
        return ""
    if ("text", "leading zeros") in counts:
        covered = counts.pop(("text", "leading zeros")) + counts.pop(("integer", ""), 0)
        share = round(100 * covered / total)
        return f"text code with leading zeros, keep as text ({share}%)" if share >= 50 else ""
    best = max(counts.values())
    share = round(100 * best / total)
    if share < 50:
        return ""
    leaders = [c for c, n in counts.items() if n == best]
    kinds = list(dict.fromkeys(k for k, _ in leaders))
    if "integer" in kinds and len(leaders) > 1:
        leaders = [c for c in leaders if c[0] == "integer"] + [c for c in leaders if c[0] != "integer"]
        alternatives = [f for k, f in leaders[1:] if f]
        return f"integer ({share}%){'; or date ' + ', '.join(alternatives) if alternatives else ''}"
    kind = kinds[0]
    formats = [f for k, f in leaders if k == kind and f]
    if len(formats) > 1:
        return f"{kind} {' or '.join(formats)}: ambiguous ({share}%)"
    return f"{kind}{' ' + formats[0] if formats else ''} ({share}%)"


def kinds(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    if not total or set(counts) <= {"text"}:
        return ""
    return ", ".join(f"{k} {round(100 * n / total)}%" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
