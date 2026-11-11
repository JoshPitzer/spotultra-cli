import hashlib
import json
import math
import re

from ..core.design import elements
from ..core.report import controls, pbir, slots, theme
from ..errors import ProjectError

ITEM_KEYS = {"id", "kind", "box", "radius", "shadow", "state", "label", "icon", "action"}
LABEL_KEYS = {"text", "box", "alignment", "typography"}
ICON_KEYS = {"name", "box", "size", "placement", "weight"}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
STATES = ("default", "hover", "press", "disabled")


def _elements(entry: dict) -> list[dict]:
    measured = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            measured.setdefault(tuple(item["box"]), item)
    return [measured[box] for box in slots.reading_order(list(measured))]


def _box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _contains(outer: tuple, inner: tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _number(value: object, minimum: float, *, above: bool = False) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and (value > minimum if above else value >= minimum)


def _label(value: object, parent: tuple) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != LABEL_KEYS or not isinstance(value["text"], str) or not value["text"].strip():
        raise ProjectError("--design: a control label states text, box, alignment and typography")
    box = _box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: the control label box must lie within its child control: {value['box']} is not inside {list(parent)}")
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError("--design: control label alignment must be left, center or right")
    style = value["typography"]
    problems = theme.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError("--design: control label typography: " + "; ".join(problems))
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: controls support normal or bold weight and none or underline decoration")
    return {
        "text": value["text"],
        "box": list(box),
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
    }


def _icon(value: object, parent: tuple) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != ICON_KEYS:
        raise ProjectError("--design: a control icon states name, box, size, placement and weight")
    box = _box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: the control icon box must lie within its child control: {value['box']} is not inside {list(parent)}")
    if value["name"] not in controls.ICON_SHAPES:
        raise ProjectError(f"--design: icon name must be one of {', '.join(controls.ICON_SHAPES)}")
    if not _number(value["size"], 0, above=True) or not _number(value["weight"], 0):
        raise ProjectError("--design: icon size must be positive and weight must be zero or above")
    if value["placement"] not in ("left", "right", "above", "below", "custom"):
        raise ProjectError("--design: icon placement must be left, right, above, below or custom")
    return {**value, "box": list(box)}


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != ITEM_KEYS:
        raise ProjectError(f"--design: each control child states exactly {', '.join(sorted(ITEM_KEYS))}")
    identity = value["id"]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity in used:
        raise ProjectError("--design: control child ids must be unique identifiers starting with a letter")
    used.add(identity)
    box = _box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: every child box must lie within its measured outer control: {value['box']} is not inside {list(parent)}")
    if value["kind"] not in ("button", "text"):
        raise ProjectError("--design: a control child kind is button or text")
    radius = value["radius"]
    if type(radius) is not int or radius < 0 or radius > min(box[2] - box[0], box[3] - box[1]) // 2:
        raise ProjectError("--design: control radius must be a whole number fitting within its child box")
    if type(value["shadow"]) is not bool or value["state"] not in ("normal", "selected"):
        raise ProjectError("--design: control shadow is true or false and state is normal or selected")
    label, icon = _label(value["label"], box), _icon(value["icon"], box)
    action = value["action"]
    if value["kind"] == "text":
        if label is None or icon is not None or action is not None or radius or value["shadow"] or value["state"] != "normal":
            raise ProjectError("--design: text controls have a label, no icon/action, square shape, no shadow and normal state")
    else:
        if label is None and icon is None:
            raise ProjectError("--design: a button must show a label or an icon")
        if not isinstance(action, dict) or set(action) != {"intent", "binding"} or not isinstance(action["intent"], str) or not action["intent"].strip():
            raise ProjectError("--design: button action states a descriptive intent and an explicit binding or null")
        problems = controls.binding_problems(action["binding"])
        if problems:
            raise ProjectError("--design: " + "; ".join(problems))
        action = {"intent": action["intent"], "binding": dict(action["binding"]) if action["binding"] is not None else None}
    return {
        **{key: value[key] for key in ("id", "kind", "radius", "shadow", "state")},
        "box": list(box),
        "label": label,
        "icon": icon,
        "action": action,
    }


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured controls layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for controls is a list of outer boxes with interpreted child items")
    boxes = [tuple(item["box"]) for item in _elements(entry)]
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != {"box", "items"}:
            raise ProjectError("--design: each outer control states exactly box and items")
        box = _box(group["box"])
        if box is None or box not in boxes or box in found:
            why = "named twice" if box in found else f"not one of {sorted(map(list, boxes))}"
            raise ProjectError(f"--design: each outer box must name one unique current measured control: {group['box']} is {why}")
        if not isinstance(group["items"], list) or not group["items"]:
            raise ProjectError("--design: every outer control needs at least one interpreted child item")
        found[box] = {"box": list(box), "items": [_item(item, box, used) for item in group["items"]]}
    if set(found) != set(boxes):
        raise ProjectError("--design: state every current outer control exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    measured = _elements(entry)
    return {
        "value": [{"box": list(item["box"]), "items": []} for item in measured],
        "candidates": measured,
        "uncertainties": ["control_design"],
    }


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in _elements(entry)
    ]
    return hashlib.sha256(json.dumps({"design": entry.get("design"), "elements": measured}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("control_visuals_source") != fingerprint(entry):
        out.append("control visuals are missing or stale for the current staged interpretation")
    records = entry.get("control_visuals")
    if not isinstance(records, list):
        return [*out, "control visuals must be a list of outer boxes and interpreted child visuals"]
    expected = {tuple(group["box"]): group for group in chosen}
    seen = set()
    for group in records:
        if not isinstance(group, dict) or set(group) != {"box", "items"} or _box(group["box"]) not in expected:
            out.append("control visuals must name only current outer control boxes")
            continue
        box = tuple(group["box"])
        if box in seen:
            out.append("control visuals must name each outer control once")
        seen.add(box)
        out += controls.definition_problems({"items": group["items"]}, box)
        if not isinstance(group["items"], list):
            continue
        originals = {item["id"]: item for item in expected[box]["items"]}
        saved_ids = [item["id"] for item in group["items"] if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if len(saved_ids) != len(originals) or set(saved_ids) != set(originals):
            out.append("control visuals must preserve every interpreted child exactly once")
        for item in group["items"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
                continue
            source = originals[item["id"]]
            action = source["action"] or {"intent": None, "binding": None}
            expected_meta = {
                **{key: source[key] for key in ("id", "kind", "box", "state")},
                "label": source["label"]["text"] if source["label"] else None,
                "intent": action["intent"],
                "binding": action["binding"],
            }
            if any(item.get(key) != value for key, value in expected_meta.items()):
                out.append("control visuals must retain their interpreted child identity, content, state and action")
            for part in ("objects", "container"):
                out += theme._object_problems(f"control.{part}", item.get(part))
            if item.get("label") is not None:
                style = item.get("label_style")
                if isinstance(style, dict):
                    if style.get("alignment") not in ("left", "center", "right"):
                        out.append("control label alignment must be left, center or right")
                    style = {key: value for key, value in style.items() if key != "alignment"}
                out += theme.text_run_problems(style, require_typography=True)
    if seen != set(expected):
        out.append("control visuals must cover exactly the current outer controls")
    return out


def _glyph_colour(layer, box: list) -> str:
    look = elements.look(layer, tuple(box))
    return look.get("ink", look["fill"])


def _states(properties: dict) -> list[dict]:
    return [{"selector": {"id": state}, "properties": dict(properties)} for state in STATES]


def _margins(box: list, parent: list, alignment: str) -> dict:
    left = box[0] - parent[0] if alignment == "left" else max(0, box[0] + box[2] - parent[0] - parent[2]) if alignment == "center" else 0
    right = parent[2] - box[2] if alignment == "right" else max(0, parent[0] + parent[2] - box[0] - box[2]) if alignment == "center" else 0
    down = box[1] + box[3] - parent[1] - parent[3]
    return {"leftMargin": left, "rightMargin": right, "topMargin": max(0, down), "bottomMargin": max(0, -down)}


def _button(item: dict, layer, label_style: dict) -> dict:
    look = elements.look(layer, tuple(item["box"]))
    label, icon = item["label"], item["icon"]
    text = (
        {
            "fontFamily": label_style["fontFamily"],
            "fontSize": pbir.points(label_style["fontSize"]),
            "fontColor": {"solid": label_style["color"]},
            "bold": label_style["fontWeight"] == "bold",
            "italic": label_style["fontStyle"] in ("italic", "oblique"),
            "underline": label_style["textDecoration"] == "underline",
            "horizontalAlignment": label["alignment"],
            **_margins(label["box"], item["box"], label["alignment"]),
        }
        if label
        else {}
    )
    icon_props = {"shapeType": "blank", "placement": "left"}
    if icon:
        placement = icon["placement"] if label else "custom"
        alignment = "left" if label and placement == "left" else "right" if label and placement == "right" else "center"
        icon_props = {
            "shapeType": icon["name"],
            "lineColor": {"solid": _glyph_colour(layer, icon["box"])},
            "lineWeight": icon["weight"],
            "iconSize": float(icon["size"]),
            "placement": placement,
            "horizontalAlignment": alignment,
            "verticalAlignment": "middle",
            **_margins(icon["box"], item["box"], alignment),
        }
    radius = item["radius"]
    shape = "rectangle" if radius == 0 else "rectangleRoundedByPixel"
    outlined = bool(look.get("outline"))
    return {
        "text": [{"properties": {"show": label is not None}}, *_states(text)],
        "icon": [{"properties": {"show": icon is not None}}, *_states(icon_props)],
        "fill": [{"properties": {"show": True}}, *_states({"fillColor": {"solid": look["fill"]}, "transparency": 0})],
        "outline": [{"properties": {"show": outlined}}, *_states({"lineColor": {"solid": look.get("outline", look["fill"])}, "weight": 1, "transparency": 0})],
        "shape": [
            {"properties": {"tileShape": shape, "rectangleRoundedCurve": radius}},
            *_states({"tileShape": shape, "rectangleRoundedCurve": radius}),
        ],
    }


def materialize(entry: dict, layer) -> list[dict]:
    chosen = validate(entry, entry.get("design"))
    groups = []
    for group in chosen:
        children = []
        for item in group["items"]:
            label, action = item["label"], item["action"] or {"intent": None, "binding": None}
            label_style = {"color": _glyph_colour(layer, label["box"]), **label["typography"], "alignment": label["alignment"]} if label else {}
            container = {
                "background": [{"properties": {"show": False}}],
                "border": [{"properties": {"show": False, "radius": 0}}],
                "dropShadow": [{"properties": {"show": item["shadow"]}}],
                "padding": [{"selector": {"id": "default"}, "properties": {side: 0 for side in ("left", "top", "right", "bottom")}}],
                "title": [{"properties": {"show": False}}],
                "visualHeader": [{"properties": {"show": False}}],
            }
            children.append(
                {
                    **{key: item[key] for key in ("id", "kind", "box", "state")},
                    "label": label["text"] if label else None,
                    "label_style": label_style,
                    "intent": action["intent"],
                    "binding": action["binding"],
                    "objects": _button(item, layer, label_style) if item["kind"] == "button" else {},
                    "container": container,
                }
            )
        groups.append({"box": list(group["box"]), "items": children})
    return groups
