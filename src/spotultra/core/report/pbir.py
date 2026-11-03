import re
import uuid

from .theme import Theme

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"


def literal(value) -> dict:
    if isinstance(value, bool):
        return {"expr": {"Literal": {"Value": "true" if value else "false"}}}
    if isinstance(value, (int, float)):
        return {"expr": {"Literal": {"Value": f"{value}D"}}}
    return {"expr": {"Literal": {"Value": "'" + str(value).replace("'", "''") + "'"}}}


def solid(hex_color: str) -> dict:
    return {"solid": {"color": literal(hex_color)}}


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


def container(theme: Theme, title: str | None = None, background: str | None = "panel", border: bool = True) -> dict:
    title_props = {"show": literal(bool(title))} | ({"text": literal(title)} if title else {})
    out = {"title": [{"properties": title_props}]}
    if background != "panel":
        props = {"show": literal(background is not None)}
        if background:
            props["color"] = solid(theme.color(background))
        out["background"] = [{"properties": props}]
    if not border:
        out["border"] = [{"properties": {"show": literal(False)}}]
    return out


def padding(vertical: int, horizontal: int) -> dict:
    return {"top": literal(vertical), "bottom": literal(vertical), "left": literal(horizontal), "right": literal(horizontal)}


def text_run(text: str, size: str, color: str, bold: bool = False, family: str | None = None) -> dict:
    style = {"fontSize": size, "color": color} | ({"fontFamily": family} if family else {}) | ({"fontWeight": "bold"} if bold else {})
    return {"value": text, "textStyle": style}


def paragraphs(theme: Theme, text: str) -> list[dict]:
    regular, semibold = theme.font("family"), theme.font("family_semibold")
    out = []
    for line in str(text).strip().split("\n"):
        if line.startswith("# "):
            out.append({"textRuns": [text_run(line[2:], theme.font("heading"), theme.color("ink"), True, semibold)]})
            continue
        match = re.match(r"^\*\*(.+?)\*\*\s*(.*)$", line)
        if match:
            runs = [
                text_run(match.group(1) + " ", theme.font("text"), theme.color("ink"), True, semibold),
                text_run(match.group(2), theme.font("text"), theme.color("body"), family=regular),
            ]
        else:
            runs = [text_run(line, theme.font("text"), theme.color("body"), family=regular)]
        out.append({"textRuns": runs})
    return out


def gradient(theme: Theme, measure_field: dict, query_ref: str) -> list[dict]:
    def stop(key: str) -> dict:
        return {"color": {"Literal": {"Value": f"'{theme.color(key)}'"}}}

    rule = {
        "linearGradient2": {"min": stop("heatmap_low"), "max": stop("heatmap_high"), "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}
    }
    fill = {"solid": {"color": {"expr": {"FillRule": {"Input": measure_field, "FillRule": rule}}}}}
    return [
        {
            "properties": {"fontSize": literal(theme.font("data_label")), "backColor": fill},
            "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": query_ref},
        }
    ]


def tint(hex_color: str, amount: float) -> str:
    r, g, b = (int(hex_color[i : i + 2], 16) for i in (1, 3, 5))
    r, g, b = (round(c + (255 - c) * amount) for c in (r, g, b))
    return f"#{r:02X}{g:02X}{b:02X}"


def stable_id(prefix: str, *parts: str) -> str:
    return f"{prefix}-{uuid.uuid5(uuid.NAMESPACE_URL, '|'.join(parts))}"


def label_chars(width: int, label_pt: float, inner: int = 32) -> int:
    return int((width - inner) / (label_pt * 1.333 * 0.5))


def display_units(sample: str, width: int, value_pt: float, inner: int = 32) -> tuple[str, int | None]:
    char_px = value_pt * 1.333 * 0.58
    digits = sum(ch.isdigit() for ch in sample.split(".")[0])
    if sample.startswith("$") and digits >= 7:
        return "1000000", 1
    if len(sample) * char_px <= width - inner or "%" in sample:
        return "0", None
    return ("1000000", 1) if sample.startswith("$") else ("1000", 1)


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


def value_gradient(theme: Theme, measure_field: dict) -> list[dict]:
    base = theme.data_colors[0]
    rule = {
        "linearGradient2": {
            "min": {"color": {"Literal": {"Value": f"'{tint(base, 0.78)}'"}}},
            "max": {"color": {"Literal": {"Value": f"'{base}'"}}},
            "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}},
        }
    }
    fill = {"solid": {"color": {"expr": {"FillRule": {"Input": measure_field, "FillRule": rule}}}}}
    return [{"properties": {"fill": fill}, "selector": {"data": [{"dataViewWildcard": {"matchingOption": 0}}]}}]
