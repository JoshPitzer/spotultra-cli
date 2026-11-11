import re
import unicodedata
import uuid
from datetime import datetime, timezone

from ...errors import SpecError

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"


def literal(value) -> dict:
    if value is None:
        return {"expr": {"Literal": {"Value": "null"}}}
    if isinstance(value, bool):
        return {"expr": {"Literal": {"Value": "true" if value else "false"}}}
    if isinstance(value, (int, float)):
        return {"expr": {"Literal": {"Value": f"{value}D"}}}
    return {"expr": {"Literal": {"Value": "'" + str(value).replace("'", "''") + "'"}}}


def solid(hex_color: str) -> dict:
    return {"solid": {"color": literal(hex_color)}}


def datetime_literal(value) -> dict:
    try:
        if not isinstance(value, (str, datetime)):
            raise ValueError
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        encoded = parsed.isoformat(timespec="microseconds")
    except ValueError:
        raise SpecError("dateTime appearance values must be valid ISO date/time literals") from None
    return {"expr": {"Literal": {"Value": f"datetime'{encoded}'"}}}


def resource(name: str) -> dict:
    return {"expr": {"ResourcePackageItem": {"PackageName": "RegisteredResources", "PackageType": 1, "ItemName": name}}}


def measure_color(measure_field: dict) -> dict:
    return {"solid": {"color": {"expr": measure_field}}}


def field(kind: str, entity: str, prop: str) -> dict:
    return {kind: {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}


def projection(kind: str, entity: str, prop: str, label: str | None = None) -> dict:
    p = {"field": field(kind, entity, prop), "queryRef": f"{entity}.{prop}", "nativeQueryRef": prop}
    if label:
        p["displayName"] = label
    return p


def categorical_filter(name: str, entity: str, prop: str, values: list[str], negate: bool = False) -> dict:
    condition = {
        "In": {
            "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": prop}}],
            "Values": [[{"Literal": {"Value": v}}] for v in values],
        }
    }
    if negate:
        condition = {"Not": {"Expression": condition}}
    return {
        "name": name,
        "field": field("Column", entity, prop),
        "type": "Categorical",
        "howCreated": "User",
        "filter": {"Version": 2, "From": [{"Name": "t", "Entity": entity, "Type": 0}], "Where": [{"Condition": condition}]},
    }


def topn_filter(name: str, entity: str, prop: str, n: int, measure_entity: str, measure: str) -> dict:
    column = {"Column": {"Expression": {"SourceRef": {"Source": "d"}}, "Property": prop}}
    subquery = {
        "Version": 2,
        "From": [{"Name": "d", "Entity": entity, "Type": 0}, {"Name": "f", "Entity": measure_entity, "Type": 0}],
        "Select": [column | {"Name": "field"}],
        "OrderBy": [{"Direction": 2, "Expression": {"Measure": {"Expression": {"SourceRef": {"Source": "f"}}, "Property": measure}}}],
        "Top": n,
    }
    return {
        "name": name,
        "field": field("Column", entity, prop),
        "type": "TopN",
        "howCreated": "User",
        "filter": {
            "Version": 2,
            "From": [{"Name": "subquery", "Expression": {"Subquery": {"Query": subquery}}, "Type": 2}, {"Name": "d", "Entity": entity, "Type": 0}],
            "Where": [{"Condition": {"In": {"Expressions": [column], "Table": {"SourceRef": {"Source": "subquery"}}}}}],
        },
    }


def styled(node, where: str = ""):
    if isinstance(node, dict):
        if set(node) == {"resource"}:
            return resource(node["resource"])
        if set(node) == {"solid"}:
            return solid(node["solid"])
        if set(node) == {"dateTime"}:
            return datetime_literal(node["dateTime"])
        return {k: (v if k == "selector" else styled(v, f"{where}.{k}")) for k, v in node.items()}
    if isinstance(node, list):
        return [styled(v, where) for v in node]
    return literal(node)


def merge_entries(objects: dict, key: str, entries: list) -> None:
    existing = objects.setdefault(key, [])
    for entry in entries:
        matched = next((e for e in existing if e.get("selector") == entry.get("selector")), None)
        if matched is not None:
            matched.setdefault("properties", {}).update(entry.get("properties", {}))
        else:
            existing.append(entry)


def panel_container(style: dict) -> dict:
    native = styled(style)
    for source, entry in zip(style.get("border", []), native.get("border", []), strict=True):
        properties = source["properties"]
        if properties.get("show") is False and isinstance(properties.get("radius"), (int, float)) and properties["radius"] > 0:
            border = entry["properties"]
            border.update(show=literal(True), width=literal(0))
            fill = next((background["properties"].get("color") for background in native.get("background", []) if not background.get("selector")), None)
            if fill:
                border["color"] = fill
    return native


def properties(objects: dict, key: str, index: int = 0) -> dict:
    entries = objects.setdefault(key, [])
    while len(entries) <= index:
        entries.append({"properties": {}})
    return entries[index].setdefault("properties", {})


def run(text: str, style: dict) -> dict:
    transform = style.get("transform", "none")
    value = text.upper() if transform == "upper" else text.lower() if transform == "lower" else text
    spacing = style.get("character_spacing", "")
    if spacing:
        value = re.sub(r"\S+", lambda match: spacing.join(_characters(match.group())), value)
    return {"value": value, "textStyle": {k: v for k, v in style.items() if k not in ("transform", "character_spacing", "alignment")}}


def _characters(word: str) -> list[str]:
    out: list[str] = []
    for char in word:
        code = ord(char)
        attached = unicodedata.category(char).startswith("M") or char == "\u200d" or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F
        regional_pair = out and len(out[-1]) == 1 and 0x1F1E6 <= ord(out[-1]) <= 0x1F1FF and 0x1F1E6 <= code <= 0x1F1FF
        if out and (attached or regional_pair or out[-1].endswith("\u200d")):
            out[-1] += char
        else:
            out.append(char)
    return out


def paragraphs(runs: dict, text: str) -> list[dict]:
    out = []
    for line in str(text).strip().split("\n"):
        if line.startswith("# "):
            out.append({"textRuns": [run(line[2:], runs["heading"])]})
            continue
        match = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", line)
        parts = [run(match.group(1) + " ", runs["lead"]), run(match.group(2), runs["body"])] if match else [run(line, runs["body"])]
        out.append({"textRuns": parts})
    return out


def gradient(low: str, high: str, nulls: str, measure_field: dict) -> dict:
    rule = {
        "linearGradient2": {
            "min": {"color": {"Literal": {"Value": f"'{low}'"}}},
            "max": {"color": {"Literal": {"Value": f"'{high}'"}}},
            "nullColoringStrategy": {"strategy": {"Literal": {"Value": f"'{nulls}'"}}},
        }
    }
    return {"solid": {"color": {"expr": {"FillRule": {"Input": measure_field, "FillRule": rule}}}}}


def stable_id(prefix: str, *parts: str) -> str:
    return f"{prefix}-{uuid.uuid5(uuid.NAMESPACE_URL, '|'.join(parts))}"


def points(size: str) -> float:
    value = str(size)
    return float(value[:-2]) * 0.75 if value.endswith("px") else float(value.removesuffix("pt"))


def label_chars(width: int, label_pt: float, fit: dict) -> int:
    return int((width - fit["inner"]) / (label_pt * fit["pt_px"] * fit["label_char"]))


def display_units(sample: str, width: int, value_pt: float, fit: dict) -> tuple[str, int | None]:
    units = fit["units"]
    char_px = value_pt * fit["pt_px"] * fit["value_char"]
    digits = sum(ch.isdigit() for ch in sample.split(".")[0])
    currency = sample.startswith(str(units["currency_marker"]))
    if currency and digits >= int(units["currency_min_digits"]):
        return str(units["currency_scale"]), int(units["precision"])
    if len(sample) * char_px <= width - fit["inner"] or any(str(w) in sample for w in units["never_scale"]):
        return "0", None
    return str(units["currency_scale"] if currency else units["other_scale"]), int(units["precision"])


def bookmark(name: str, label: str, page_id: str, shown: list[str], hidden: list[str]) -> dict:
    state = {n: {"singleVisual": {}} for n in shown} | {n: {"singleVisual": {"display": {"mode": "hidden"}}} for n in hidden}
    return {
        "$schema": f"{SCHEMA}/bookmark/2.1.0/schema.json",
        "name": name,
        "displayName": label,
        "options": {
            "targetVisualNames": shown + hidden,
            "suppressData": True,
            "suppressDisplay": False,
            "suppressActiveSection": True,
            "applyOnlyToTargetVisuals": False,
        },
        "explorationState": {"version": "1.3", "activeSection": page_id, "sections": {page_id: {"visualContainers": state}}},
    }


def drillthrough_binding(page_id: str, filter_name: str, column_field: dict) -> dict:
    return {"name": "Pod", "type": "Drillthrough", "parameters": [{"name": f"{page_id}_param", "boundFilter": filter_name, "fieldExpr": column_field}]}
