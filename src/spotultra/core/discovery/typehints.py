import re
from datetime import date

from ... import config
from .. import library

MESSAGES_PATH = ("messages", "core", "discovery.yaml")
TEXT_TYPES = {"Text", "Any"}


def _hints() -> dict:
    return library.exchange_names()["profile_hints"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["hints"]


def _valid(y: int, m: int, d: int) -> bool:
    try:
        date(y if y > 99 else _hints()["century"] + y, m, d)
        return True
    except ValueError:
        return False


def _time_format(match: re.Match) -> str:
    if not match.group("time"):
        return ""
    sep = "'T'" if match.group("time")[0] == _hints()["time_separator"] else " "
    hours = "HH" if len(match.group("h")) == 2 else "H"
    seconds = ":ss" + ("." + "f" * (len(match.group("frac")) - 1) if match.group("frac") else "") if match.group("s") else ""
    return f"{sep}{hours}:mm{seconds}"


def _date_kind(match: re.Match) -> str:
    kinds = _hints()["kinds"]
    if match.group("zone"):
        return kinds["datetimezone"]
    return kinds["datetime"] if match.group("time") else kinds["date"]


def _classify(value: str) -> list[tuple[str, str]]:
    hints = _hints()
    kinds = hints["kinds"]
    text = value.strip()
    if text.lower() in hints["booleans"]:
        return [(kinds["boolean"], "")]
    if re.match(hints["integer"], text):
        if re.match(hints["leading_zero"], text):
            return [("text", "leading zeros")]
        out = [(kinds["integer"], "")]
        compact = re.match(hints["compact"], text)
        if compact and _valid(int(compact["y"]), int(compact["a"]), int(compact["b"])):
            out.append((kinds["date"], "yyyyMMdd"))
        return out
    if re.match(hints["decimal_point"], text):
        return [(kinds["decimal"], "")]
    if re.match(hints["decimal_comma"], text):
        return [(kinds["decimal"], _texts()["comma_decimal"])]
    ymd = re.match(hints["ymd"] + hints["time_tail"], text)
    if ymd and _valid(int(ymd["y"]), int(ymd["a"]), int(ymd["b"])):
        sep = ymd["sep"]
        zone = "zzz" if ymd["zone"] else ""
        return [(_date_kind(ymd), f"yyyy{sep}MM{sep}dd{_time_format(ymd)}{zone}")]
    xyy = re.match(hints["xyy"] + hints["time_tail"], text)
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
    hints, texts = _hints(), _texts()
    integer = hints["kinds"]["integer"]
    if ("text", "leading zeros") in counts:
        covered = counts.pop(("text", "leading zeros")) + counts.pop((integer, ""), 0)
        share = round(100 * covered / total)
        return texts["leading_zeros"].format(share=share) if share >= hints["share"] else ""
    best = max(counts.values())
    share = round(100 * best / total)
    if share < hints["share"]:
        return ""
    leaders = [c for c, n in counts.items() if n == best]
    kinds = list(dict.fromkeys(k for k, _ in leaders))
    if integer in kinds and len(leaders) > 1:
        leaders = [c for c in leaders if c[0] == integer] + [c for c in leaders if c[0] != integer]
        alternatives = [f for k, f in leaders[1:] if f]
        if alternatives:
            return texts["alternatives"].format(kind=integer, share=share, formats=", ".join(alternatives))
        return texts["single"].format(kind=integer, share=share)
    kind = kinds[0]
    formats = [f for k, f in leaders if k == kind and f]
    if len(formats) > 1:
        return texts["ambiguous"].format(kind=kind, formats=texts["either"].join(formats), share=share)
    return texts["formatted"].format(kind=kind, format=formats[0], share=share) if formats else texts["single"].format(kind=kind, share=share)


def kinds(counts: dict[str, int]) -> str:
    total = sum(counts.values())
    if not total or set(counts) <= {library.spec_keys()["discovery"]["text_kind"]}:
        return ""
    return ", ".join(_texts()["kind_share"].format(kind=k, share=round(100 * n / total)) for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
