from .....core.design import elements
from .....core.report import pbir
from . import design

STATES = ("default", "hover", "press", "disabled")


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
    chosen = design.validate(entry, entry.get("design"))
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
