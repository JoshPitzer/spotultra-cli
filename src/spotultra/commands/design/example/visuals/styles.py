from copy import deepcopy

from .....core.design import constants, elements, shades
from .....core.report import authoring as native_authoring
from .....core.report import pbir
from . import design, samples

INSIDE = "Inside"
OUTLINE_BITS = {"top": 1, "right": 2, "bottom": 4, "left": 8}


def _colour(layer, box: list, glyph: bool = False) -> str:
    look = elements.look(layer, tuple(box))
    return look.get("ink", look["fill"]) if glyph else look["fill"]


def single(properties: dict) -> list[dict]:
    return [{"properties": properties}]


def shadow_properties(value: object) -> dict:
    if value is False:
        return {"show": False}
    return {
        "show": True,
        "preset": "Custom",
        "position": value["position"],
        "color": {"solid": value["color"]},
        "angle": value["angle"],
        "shadowBlur": value["blur"],
        "shadowDistance": value["distance"],
        "shadowSpread": value["spread"],
        "transparency": value["transparency"],
    }


def _text(role: dict, layer, colour: str = "fontColor") -> dict:
    style = role["typography"]
    return {
        "fontFamily": style["fontFamily"],
        "fontSize": pbir.points(style["fontSize"]),
        colour: {"solid": _colour(layer, role["box"], True)},
        "bold": style["fontWeight"] == "bold",
        "italic": style["fontStyle"] in ("italic", "oblique"),
        "underline": style["textDecoration"] == "underline",
    }


def _background(role: dict, layer, panel: list | None) -> dict:
    sample = role["background"] if role["background"] is not None else panel or role["box"]
    return {"backColor": {"solid": _colour(layer, sample)}}


def _container(chosen: dict, layer) -> dict:
    surface = chosen["surface"]
    shadow = samples.shadowed(surface["shadow"], layer.size)
    out = {
        "background": single(
            {
                "show": surface["background"] is not None,
                "transparency": 0,
                **({"color": {"solid": _colour(layer, surface["background"])}} if surface["background"] else {}),
            }
        ),
        "border": single(
            {
                "show": surface["border"] is not None,
                "radius": surface["radius"],
                **({"color": {"solid": _colour(layer, surface["border"])}} if surface["border"] else {}),
            }
        ),
        "dropShadow": single(shadow_properties(shadow)),
        "padding": [{"properties": dict.fromkeys(("left", "top", "right", "bottom"), surface["padding"]), "selector": {"id": "default"}}],
    }
    for name, key in (("title", "title"), ("subtitle", "subTitle")):
        role = chosen[name]
        out[key] = single({"show": role is not None, **({**_text(role, layer), "alignment": role["alignment"]} if role else {})})
    return out


def _unreadable(ink: str, surface: str) -> bool:
    return shades.colour_distance(shades.parse_colour(ink), shades.parse_colour(surface)) <= constants.CONTENT_TOLERANCE


def _chart_objects(chosen: dict, layer) -> dict:
    chart = chosen["chart"]
    marks = chart["marks"]
    out = {"dataPoint": single({"fillTransparency": marks["transparency"], "borderShow": marks["border"], "borderColorMatchFill": True})}
    for name, groups, colour in (
        ("axis", ("categoryAxis", "valueAxis"), "labelColor"),
        ("legend", ("legend",), "labelColor"),
        ("labels", ("labels",), "color"),
    ):
        role = chart[name]
        properties = {"show": role is not None, **(_text(role, layer, colour) if role else {})}
        if name == "labels" and role:
            properties["horizontalAlignment"] = role["alignment"]
            properties["labelPosition"] = role["position"]
            if not role["position"].startswith(INSIDE) and _unreadable(properties[colour]["solid"], elements.look(layer, tuple(chosen["box"]))["fill"]):
                del properties[colour]
        if name == "legend" and role:
            properties["position"] = role["position"]
        for group in groups:
            out[group] = single(dict(properties))
    return out


def _outline_properties(value: dict | None, layer) -> dict:
    if value is None:
        return {"outlineStyle": 0, "outlineWeight": 0}
    return {
        "outlineStyle": sum(OUTLINE_BITS[edge] for edge in value["edges"]),
        "outlineColor": {"solid": _colour(layer, value["color"])},
        "outlineWeight": value["width"],
    }


def _databars(grid: dict, layer) -> list[dict]:
    return [
        {
            "index": column["index"],
            "type": column["type"],
            **{key: _colour(layer, bars[key]) if bars[key] else None for key in ("positive", "negative", "axis")},
            **{key: bars[key] for key in ("hide_text", "reverse")},
        }
        for column in grid["columns"]
        if (bars := column["databars"]) is not None
    ]


def _grid_objects(chosen: dict, layer) -> dict:
    grid = chosen["grid"]
    header, values, total = grid["header"], grid["values"], grid["total"]
    panel = chosen["surface"]["background"]
    value_properties = {**_text(values, layer), **_background(values, layer, panel), **_outline_properties(values["outline"], layer)}
    value_properties["backColorPrimary"] = value_properties["backColor"]
    value_properties["backColorSecondary"] = {"solid": _colour(layer, grid["alternate"])} if grid["alternate"] else value_properties["backColor"]
    out = {
        "columnHeaders": single(
            {
                **_text(header, layer),
                **_background(header, layer, panel),
                **_outline_properties(header["outline"], layer),
                "alignment": header["alignment"].title(),
            }
        ),
        "values": single(value_properties),
        "rowHeaders": single(
            {
                **_text(values, layer),
                **_background(values, layer, panel),
                **_outline_properties(values["outline"], layer),
                "alignment": values["alignment"].title(),
            }
        ),
        "columnFormatting": single({"alignment": values["alignment"].title()}),
        "total": single(
            {
                "totals": total is not None,
                **(_outline_properties(total["outline"] if total else None, layer)),
                **({**_text(total, layer), **_background(total, layer, panel)} if total else {}),
            }
        ),
    }
    lines = {}
    for side, suffix in (("horizontal", "Horizontal"), ("vertical", "Vertical")):
        sample = grid["lines"][side]
        lines[f"grid{suffix}"] = sample is not None
        lines[f"grid{suffix}Weight"] = grid["lines"]["width"]
        if sample:
            lines[f"grid{suffix}Color"] = {"solid": _colour(layer, sample)}
    out["grid"] = single(lines)
    return out


def materialize(entry: dict, layer, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    result = []
    for chosen in design.validate(entry, entry.get("design"), registry, authoring):
        explicit = design.named_appearance(chosen, registry, authoring)
        objects = _chart_objects(chosen, layer) if chosen["chart"] else _grid_objects(chosen, layer) if chosen["grid"] else {}
        container = _container(chosen, layer)
        definition = design.authoring_definition(chosen["visual"], registry, authoring) if authoring is not None else None
        objects = native_authoring.native_objects(definition, objects)
        container = native_authoring.native_objects(definition, container, "visualContainerObjects")
        for part, target in (("objects", objects), ("container", container)):
            for group, entries in explicit[part].items():
                pbir.merge_entries(target, group, deepcopy(entries))
        result.append(
            {
                "box": chosen["box"],
                "style": {
                    **{key: chosen[key] for key in ("preview_component", "unrepresented") if key in chosen},
                    **({"legend_binding": legend["binding"]} if (legend := (chosen["chart"] or {}).get("legend")) and "binding" in legend else {}),
                    "kind": chosen["kind"],
                    "visual": chosen["visual"],
                    "palette": [_colour(layer, sample) for sample in chosen["palette"]],
                    "objects": objects,
                    "container": container,
                    "gradient": chosen["chart"]["marks"]["gradient"] if chosen["chart"] else False,
                    "heatmap": chosen["grid"]["heatmap"] if chosen["grid"] else False,
                    "databars": _databars(chosen["grid"], layer) if chosen["grid"] else [],
                },
            }
        )
    return result
