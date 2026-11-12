from .....core.design import elements
from .....core.report import pbir
from . import design


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    return [{"properties": properties, **({"selector": {"id": "default"}} if state else {})}]


def _colour(layer, box: list, *, stroke: bool = False) -> str:
    look = elements.look(layer, tuple(box))
    return look.get("outline", look.get("ink", look["fill"])) if stroke else look["fill"]


def _text(role: dict, layer, *, advanced: bool = False) -> dict:
    style = role["typography"]
    look = elements.look(layer, tuple(role["box"]))
    return {
        "fontFamily": style["fontFamily"],
        "fontSize" if advanced else "textSize": pbir.points(style["fontSize"]),
        "fontColor": {"solid": look.get("ink", look["fill"])},
        "bold": style["fontWeight"] == "bold",
        "italic": style["fontStyle"] in ("italic", "oblique"),
        "underline": style["textDecoration"] == "underline",
        **({"horizontalAlignment": role["alignment"]} if advanced else {}),
    }


def materialize(entry: dict, layer, modes: dict) -> list[dict]:
    found = []
    for chosen in design.validate(entry, entry.get("design"), modes):
        _, advanced = design.resolved_mode(chosen["mode"], modes)
        surface, header, items = (chosen[key] for key in ("surface", "header", "items"))
        background = _colour(layer, surface["background"]) if surface["background"] else None
        border = _colour(layer, surface["border"], stroke=True) if surface["border"] else None
        container = {
            "background": _entry(
                {"show": background is not None, "transparency": 0 if background else 100, **({"color": {"solid": background}} if background else {})}
            ),
            "border": _entry({"show": border is not None, "radius": surface["radius"], **({"color": {"solid": border}} if border else {})}),
            "dropShadow": _entry({"show": surface["shadow"]}),
            "padding": _entry({side: surface["padding"] for side in ("left", "top", "right", "bottom")}),
            "title": _entry({"show": False}),
        }
        look = elements.look(layer, tuple(items["box"]))
        if advanced:
            radius, grid = items["radius"], chosen["layout"]
            objects = {
                "layout": _entry(
                    {"orientation": 2, "rowCount": grid["rows"], "columnCount": grid["columns"], "cellPadding": grid["gap"], "backgroundShow": False}
                ),
                "value": _entry(_text(items["text"], layer, advanced=True), state=True),
                "fillCustom": _entry({"show": True, "fillColor": {"solid": look["fill"]}, "transparency": 0}, state=True),
                "outline": _entry(
                    {"show": bool(look.get("outline")), **({"lineColor": {"solid": look["outline"]}} if look.get("outline") else {})}, state=True
                ),
                "shapeCustomRectangle": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            }
            if header:
                container["title"] = _entry(
                    {
                        "show": True,
                        **{("alignment" if key == "horizontalAlignment" else key): value for key, value in _text(header, layer, advanced=True).items()},
                    }
                )
        else:
            item_text = _text(items["text"], layer)
            objects = {
                "header": _entry(
                    {
                        "show": header is not None,
                        "outlineStyle": 0,
                        **({**_text(header, layer), "background": {"solid": _colour(layer, header["box"])}} if header else {}),
                    }
                ),
                "items": _entry({**item_text, "background": {"solid": look["fill"]}, "padding": 0}),
                "date": _entry({**item_text, "background": {"solid": look["fill"]}}),
                "numericInputStyle": _entry({**item_text, "background": {"solid": look["fill"]}}),
                "dropdown": _entry(
                    {
                        "borderRadius": items["radius"],
                        "borderIndividualCorners": False,
                        "iconColor": item_text["fontColor"],
                        **({"borderColor": {"solid": look["outline"]}} if look.get("outline") else {}),
                    }
                ),
                "general": _entry(
                    {"outlineWeight": 1 if look.get("outline") else 0, **({"outlineColor": {"solid": look["outline"]}} if look.get("outline") else {})}
                ),
                "slider": _entry({"show": chosen["slider"] is not None}),
            }
            if chosen["slider"]:
                colour = _colour(layer, chosen["slider"]["box"])
                objects["slider"] = _entry(
                    {"show": True, **{key: {"solid": colour} for key in ("color", "handleFillColor", "handleBorderColor", "secondaryLineColor")}}
                )
        label = None if advanced or not header or not _beside(header["box"], items["box"]) else _label(header, items, layer)
        if label:
            objects["header"] = _entry({"show": False})
        found.append(
            {
                "box": list(chosen["box"]),
                "style": {
                    **{key: chosen[key] for key in ("mode", "field_type") if chosen[key] is not None},
                    "objects": objects,
                    "container": container,
                    **({"label": label} if label else {}),
                },
            }
        )
    return found


def _beside(header: list, items: list) -> bool:
    return (header[2] <= items[0] or items[2] <= header[0]) and header[1] < items[3] and items[1] < header[3]


def _label(header: dict, items: dict, layer) -> dict:
    text, style = _text(header, layer), header["typography"]
    return {
        "box": list(header["box"]),
        "input": list(items["box"]),
        "style": {
            "fontFamily": style["fontFamily"],
            "fontSize": style["fontSize"],
            "color": text["fontColor"]["solid"],
            "fontWeight": style["fontWeight"],
            "fontStyle": style["fontStyle"],
            "textDecoration": style["textDecoration"],
            "alignment": header["alignment"],
        },
    }
