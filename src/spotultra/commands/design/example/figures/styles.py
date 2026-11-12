from .....core.design import elements
from .....core.report import figure_components, pbir
from . import design


def _text_properties(role: dict, canvas) -> dict:
    look = elements.look(canvas, tuple(role["box"]))
    typography = role["typography"]
    weight = typography["fontWeight"]
    return {
        "fontFamily": typography["fontFamily"],
        "fontSize": pbir.points(typography["fontSize"]),
        "fontColor": {"solid": look.get("ink", look["fill"])},
        "bold": weight == "bold",
        "italic": typography["fontStyle"] in ("italic", "oblique"),
        "underline": typography["textDecoration"] == "underline",
        "horizontalAlignment": role["alignment"],
    }


def _entry(properties: dict) -> list[dict]:
    return [{"properties": properties, "selector": {"id": "default"}}]


def _compiled_child(component: dict, canvas) -> dict:
    child = {key: component[key] for key in ("role", "box", "id")}
    role = child["role"]
    if role in figure_components.TEXT_ROLES:
        child["text"] = _text_properties(component, canvas)
        if "ink" in component:
            child["text"]["fontColor"] = {"solid": elements.look(canvas, tuple(component["ink"]))["fill"]}
    if role in ("status", "decoration", "progress"):
        child["fill"] = elements.look(canvas, tuple(component.get("fill", component["box"])))["fill"]
    if role == "progress":
        child["track"] = elements.look(canvas, tuple(component["track"]))["fill"]
    if role == "status":
        child["radius"] = component["radius"]
    if role == "unsupported":
        child["reason"] = component["reason"]
    return child


def materialize(entry: dict, canvas) -> list[dict]:
    designs = design.validate(entry, entry.get("design"))
    found = []
    for chosen in designs:
        look = elements.look(canvas, tuple(chosen["box"]))
        radius, padding, label = chosen["radius"], chosen["padding"], chosen["label"]
        objects = {
            "value": _entry(_text_properties(chosen["value"], canvas)),
            "label": _entry(
                {
                    "show": label is not None,
                    "position": chosen["label_position"],
                    "matchValueAlignment": False,
                    **(_text_properties(label, canvas) if label else {}),
                }
            ),
            "spacing": _entry({"verticalSpacing": chosen["spacing"]}),
            "padding": _entry({"paddingUniform": padding, "paddingIndividual": False}),
            "layout": _entry(
                {
                    "alignment": chosen["vertical_alignment"],
                    "paddingUniform": 0,
                    "paddingIndividual": False,
                    "backgroundShow": True,
                    "backgroundFillColor": {"solid": look["fill"]},
                    "backgroundTransparency": 0,
                }
            ),
            "fillCustom": _entry({"show": True, "fillColor": {"solid": look["fill"]}, "transparency": 0}),
            "shapeCustomRectangle": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            "outline": _entry({"show": False}),
            "shadowCustom": _entry({"show": chosen["shadow"]}),
        }
        container = {
            "background": [{"properties": {"show": True, "color": {"solid": look["fill"]}, "transparency": 0}}],
            "border": [
                {"properties": {"show": bool(look.get("outline")), "radius": radius, **({"color": {"solid": look["outline"]}} if look.get("outline") else {})}}
            ],
            "dropShadow": [{"properties": {"show": chosen["shadow"]}}],
            "padding": _entry({side: 0 for side in ("left", "top", "right", "bottom")}),
        }
        found.append(
            {
                "box": list(chosen["box"]),
                "style": {
                    "objects": objects,
                    "container": container,
                    "label_text": {
                        key: label["typography"][key] if label else ("none" if key == "transform" else "") for key in ("transform", "character_spacing")
                    },
                },
            }
        )
        if chosen.get("components"):
            found[-1]["style"].update(
                components=[_compiled_child(component, canvas) for component in chosen["components"]],
                value_box=list(chosen["value"]["box"]),
                label_box=list(label["box"]) if label else None,
            )
    return found
