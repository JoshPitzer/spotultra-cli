import re
import uuid

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"


def literal(value) -> dict:
    if isinstance(value, bool):
        return {"expr": {"Literal": {"Value": "true" if value else "false"}}}
    if isinstance(value, (int, float)):
        return {"expr": {"Literal": {"Value": f"{value}D"}}}
    return {"expr": {"Literal": {"Value": "'" + str(value).replace("'", "''") + "'"}}}


def solid(hex_color: str) -> dict:
    return {"solid": {"color": literal(hex_color)}}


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
        if set(node) == {"solid"}:
            return solid(node["solid"])
        return {k: (v if k == "selector" else styled(v, f"{where}.{k}")) for k, v in node.items()}
    if isinstance(node, list):
        return [styled(v, where) for v in node]
    return literal(node)


def merge_entries(objects: dict, key: str, entries: list) -> None:
    existing = objects.setdefault(key, [])
    for entry in entries:
        plain = next((e for e in existing if "selector" not in e), None) if "selector" not in entry else None
        if plain is not None:
            plain.setdefault("properties", {}).update(entry.get("properties", {}))
        else:
            existing.append(entry)


def properties(objects: dict, key: str, index: int = 0) -> dict:
    entries = objects.setdefault(key, [])
    while len(entries) <= index:
        entries.append({"properties": {}})
    return entries[index].setdefault("properties", {})


def run(text: str, style: dict) -> dict:
    transform = style.get("transform", "none")
    value = text.upper() if transform == "upper" else text.lower() if transform == "lower" else text
    return {"value": value, "textStyle": {k: v for k, v in style.items() if k != "transform"}}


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
    return float(str(size).removesuffix("pt"))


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
