from copy import deepcopy

from .....core.design import elements
from .....errors import ProjectError
from . import design


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    return [{"properties": properties, **({"selector": {"id": "default"}} if state else {})}]


def _patch(layer, box: list):
    if min(box) < 0 or box[2] > layer.width or box[3] > layer.height:
        raise ProjectError("--design: header sample lies outside the layer canvas")
    patch = layer.crop(tuple(box))
    if "A" in patch.getbands() and patch.getchannel("A").getextrema()[0] < 255:
        raise ProjectError("--design: header sample includes an excluded or transparent layer area; correct its box")
    return patch


def _colour(layer, box: list, *, glyph: bool = False) -> str:
    _patch(layer, box)
    look = elements.look(layer, tuple(box))
    return look.get("ink", look["fill"]) if glyph else look["fill"]


def _compiled_surface(surface: dict, layer) -> dict:
    radius = surface["radius"]
    background = _colour(layer, surface["background"]) if surface["background"] else None
    border = _colour(layer, surface["border"]) if surface["border"] else None
    return {
        "objects": {
            "shape": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            "fill": [
                {"properties": {"show": background is not None}},
                {"properties": {"transparency": 0, **({"fillColor": {"solid": background}} if background else {})}, "selector": {"id": "default"}},
            ],
            "outline": [
                {"properties": {"show": border is not None}},
                {"properties": {"weight": 1, **({"lineColor": {"solid": border}} if border else {})}, "selector": {"id": "default"}},
            ],
        },
        "container": {
            "title": _entry({"show": False}),
            "background": _entry({"show": False}),
            "border": _entry({"show": False, "radius": 0}),
            "dropShadow": _entry({"show": False}),
            "visualHeader": _entry({"show": False}),
            "padding": _entry(dict.fromkeys(("left", "top", "right", "bottom"), 0), state=True),
        },
    }


def asset_file(identity: str) -> str:
    return f"header-{identity}.png"


def materialize(entry: dict, layer) -> list[dict]:
    groups = []
    for group in design.validate(entry, entry.get("design")):
        _patch(layer, group["box"])
        items = []
        for item in group["items"]:
            if item["kind"] == "image":
                _patch(layer, item["box"])
                compiled = {"asset": asset_file(item["id"])}
            else:
                compiled = {
                    "style": {**item["typography"], "color": _colour(layer, item["box"], glyph=True), "alignment": item["alignment"]},
                    "content": deepcopy(item["content"]),
                }
            items.append({**{key: item[key] for key in ("id", "kind", "box")}, **compiled})
        groups.append({"box": list(group["box"]), "surface": _compiled_surface(group["surface"], layer), "items": items})
    return groups


def assets(entry: dict, layer, image) -> dict:
    found = {}
    for group in design.validate(entry, entry.get("design")):
        for item in group["items"]:
            if item["kind"] == "image":
                patch = _patch(layer, item["box"])
                found[asset_file(item["id"])] = image.copy() if item["logo"] else patch
    return found


def logo_assets(entry: dict) -> list[str]:
    return [
        asset_file(item["id"])
        for group in entry.get("design") or []
        if isinstance(group, dict)
        for item in group.get("items") or []
        if isinstance(item, dict) and item.get("kind") == "image" and item.get("logo") is True
    ]


def asset_names(entry: dict) -> list[str]:
    return [
        item["asset"]
        for group in entry.get("header_visuals", [])
        if isinstance(group, dict) and isinstance(group.get("items"), list)
        for item in group["items"]
        if isinstance(item, dict) and item.get("kind") == "image" and isinstance(item.get("asset"), str)
    ]
