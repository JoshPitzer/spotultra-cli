from copy import deepcopy

from .....core.design import constants, elements, shades
from .....core.report import authoring as native_authoring
from .....core.report import pbir
from . import design, samples

INSIDE = pbir.names()["label_position_values"]["inside_prefix"]
OUTLINE_BITS = {samples.records()["visual_edges"][name]: bit for name, bit in pbir.names()["visual_outline_bits"].items()}


def _colour(layer, box: list, glyph: bool = False) -> str:
    element = samples.records()["element"]
    look = elements.look(layer, tuple(box))
    return look.get(element["ink"], look[element["fill"]]) if glyph else look[element["fill"]]


def single(properties: dict) -> list[dict]:
    return [{pbir.names()["objects"]["properties"]: properties}]


def shadow_properties(value: object) -> dict:
    vocab = pbir.names()
    props = vocab["properties"]
    if value is False:
        return {props["show"]: False}
    keys = samples.records()["visual_shadow"]
    return {
        props["show"]: True,
        props["preset"]: vocab["visual_shadow_values"]["preset"],
        props["position"]: value[keys["position"]],
        props["color"]: {vocab["fill"]["solid"]: value[keys["color"]]},
        props["angle"]: value[keys["angle"]],
        props["shadow_blur"]: value[keys["blur"]],
        props["shadow_distance"]: value[keys["distance"]],
        props["shadow_spread"]: value[keys["spread"]],
        props["transparency"]: value[keys["transparency"]],
    }


def _text(role: dict, layer, colour: str | None = None) -> dict:
    vocab, role_keys = pbir.names(), samples.records()["visual_role"]
    props, style_keys, named = vocab["properties"], vocab["text_style"], vocab["text_style_values"]
    style = role[role_keys["typography"]]
    return {
        props["font_family"]: style[style_keys["font_family"]],
        props["font_size"]: pbir.points(style[style_keys["font_size"]]),
        props["font_color"] if colour is None else colour: {vocab["fill"]["solid"]: _colour(layer, role[role_keys["box"]], True)},
        props["bold"]: style[style_keys["font_weight"]] == named["bold"],
        props["italic"]: style[style_keys["font_style"]] in named["slanted"],
        props["underline"]: style[style_keys["text_decoration"]] == named["underline"],
    }


def _background(role: dict, layer, panel: list | None) -> dict:
    vocab, role_keys = pbir.names(), samples.records()["visual_role"]
    sample = role[role_keys["background"]] if role[role_keys["background"]] is not None else panel or role[role_keys["box"]]
    return {vocab["properties"]["back_color"]: {vocab["fill"]["solid"]: _colour(layer, sample)}}


def _container(chosen: dict, layer) -> dict:
    keys, vocab = samples.records(), pbir.names()
    choice, surface_keys, role_keys = keys["visual_panel"], keys["visual_surface"], keys["visual_role"]
    objects, props, solid = vocab["objects"], vocab["properties"], vocab["fill"]["solid"]
    surface = chosen[choice["surface"]]
    shadow = samples.shadowed(surface[surface_keys["shadow"]], layer.size)
    out = {
        objects["background"]: single(
            {
                props["show"]: surface[surface_keys["background"]] is not None,
                props["transparency"]: 0,
                **({props["color"]: {solid: _colour(layer, surface[surface_keys["background"]])}} if surface[surface_keys["background"]] else {}),
            }
        ),
        objects["border"]: single(
            {
                props["show"]: surface[surface_keys["border"]] is not None,
                props["radius"]: surface[surface_keys["radius"]],
                **({props["color"]: {solid: _colour(layer, surface[surface_keys["border"]])}} if surface[surface_keys["border"]] else {}),
            }
        ),
        objects["drop_shadow"]: single(shadow_properties(shadow)),
        objects["padding"]: [
            {
                objects["properties"]: dict.fromkeys((props[side] for side in ("left", "top", "right", "bottom")), surface[surface_keys["padding"]]),
                objects["selector"]: {vocab["selector"]["id"]: vocab["selector_values"]["default"]},
            }
        ],
    }
    for name in ("title", "subtitle"):
        role = chosen[choice[name]]
        out[objects[name]] = single(
            {props["show"]: role is not None, **({**_text(role, layer), props["alignment"]: role[role_keys["alignment"]]} if role else {})}
        )
    return out


def _unreadable(ink: str, surface: str) -> bool:
    return shades.colour_distance(shades.parse_colour(ink), shades.parse_colour(surface)) <= constants.CONTENT_TOLERANCE


def _chart_objects(chosen: dict, layer) -> dict:
    keys, vocab = samples.records(), pbir.names()
    choice, chart_keys, marks_keys, role_keys = keys["visual_panel"], keys["visual_chart"], keys["visual_marks"], keys["visual_role"]
    objects, props, solid = vocab["objects"], vocab["properties"], vocab["fill"]["solid"]
    chart = chosen[choice["chart"]]
    marks = chart[chart_keys["marks"]]
    out = {
        objects["data_point"]: single(
            {
                props["fill_transparency"]: marks[marks_keys["transparency"]],
                props["border_show"]: marks[marks_keys["border"]],
                props["border_color_match_fill"]: True,
            }
        )
    }
    for name, groups, colour in (
        ("axis", (objects["category_axis"], objects["value_axis"]), props["label_color"]),
        ("legend", (objects["legend"],), props["label_color"]),
        ("labels", (objects["labels"],), props["color"]),
    ):
        role = chart[chart_keys[name]]
        properties = {props["show"]: role is not None, **(_text(role, layer, colour) if role else {})}
        if name == "labels" and role:
            properties[props["horizontal_alignment"]] = role[role_keys["alignment"]]
            properties[props["label_position"]] = role[role_keys["position"]]
            if not role[role_keys["position"]].startswith(INSIDE) and _unreadable(
                properties[colour][solid], elements.look(layer, tuple(chosen[choice["box"]]))[keys["element"]["fill"]]
            ):
                del properties[colour]
        if name == "legend" and role:
            properties[props["position"]] = role[role_keys["position"]]
        for group in groups:
            out[group] = single(dict(properties))
    return out


def _outline_properties(value: dict | None, layer) -> dict:
    vocab = pbir.names()
    props = vocab["properties"]
    if value is None:
        return {props["outline_style"]: 0, props["outline_weight"]: 0}
    keys = samples.records()["visual_outline"]
    return {
        props["outline_style"]: sum(OUTLINE_BITS[edge] for edge in value[keys["edges"]]),
        props["outline_color"]: {vocab["fill"]["solid"]: _colour(layer, value[keys["color"]])},
        props["outline_weight"]: value[keys["width"]],
    }


def _databars(grid: dict, layer) -> list[dict]:
    keys = samples.records()
    grid_keys, column_keys, bars_keys = keys["visual_grid"], keys["visual_column"], keys["visual_databars"]
    return [
        {
            "index": column[column_keys["index"]],
            "type": column[column_keys["type"]],
            **{key: _colour(layer, bars[bars_keys[key]]) if bars[bars_keys[key]] else None for key in ("positive", "negative", "axis")},
            **{key: bars[bars_keys[key]] for key in ("hide_text", "reverse")},
        }
        for column in grid[grid_keys["columns"]]
        if (bars := column[column_keys["databars"]]) is not None
    ]


def _grid_objects(chosen: dict, layer) -> dict:
    keys, vocab = samples.records(), pbir.names()
    choice, grid_keys, lines_keys, role_keys = keys["visual_panel"], keys["visual_grid"], keys["visual_lines"], keys["visual_role"]
    objects, props, solid = vocab["objects"], vocab["properties"], vocab["fill"]["solid"]
    grid = chosen[choice["grid"]]
    header, values, total = grid[grid_keys["header"]], grid[grid_keys["values"]], grid[grid_keys["total"]]
    panel = chosen[choice["surface"]][keys["visual_surface"]["background"]]
    value_properties = {**_text(values, layer), **_background(values, layer, panel), **_outline_properties(values[role_keys["outline"]], layer)}
    value_properties[props["back_color_primary"]] = value_properties[props["back_color"]]
    value_properties[props["back_color_secondary"]] = (
        {solid: _colour(layer, grid[grid_keys["alternate"]])} if grid[grid_keys["alternate"]] else value_properties[props["back_color"]]
    )
    out = {
        objects["column_headers"]: single(
            {
                **_text(header, layer),
                **_background(header, layer, panel),
                **_outline_properties(header[role_keys["outline"]], layer),
                props["alignment"]: header[role_keys["alignment"]].title(),
            }
        ),
        objects["values"]: single(value_properties),
        objects["row_headers"]: single(
            {
                **_text(values, layer),
                **_background(values, layer, panel),
                **_outline_properties(values[role_keys["outline"]], layer),
                props["alignment"]: values[role_keys["alignment"]].title(),
            }
        ),
        objects["column_formatting"]: single({props["alignment"]: values[role_keys["alignment"]].title()}),
        objects["total"]: single(
            {
                props["totals"]: total is not None,
                **(_outline_properties(total[role_keys["outline"]] if total else None, layer)),
                **({**_text(total, layer), **_background(total, layer, panel)} if total else {}),
            }
        ),
    }
    lines = {}
    for side, shown, weight, colour in (
        ("horizontal", props["grid_horizontal"], props["grid_horizontal_weight"], props["grid_horizontal_color"]),
        ("vertical", props["grid_vertical"], props["grid_vertical_weight"], props["grid_vertical_color"]),
    ):
        sample = grid[grid_keys["lines"]][lines_keys[side]]
        lines[shown] = sample is not None
        lines[weight] = grid[grid_keys["lines"]][lines_keys["width"]]
        if sample:
            lines[colour] = {solid: _colour(layer, sample)}
    out[objects["grid"]] = single(lines)
    return out


def materialize(entry: dict, layer, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    keys, vocab = samples.records(), pbir.names()
    choice, styled, chart_keys, marks_keys, grid_keys, role_keys = (
        keys["visual_panel"],
        keys["style_record"],
        keys["visual_chart"],
        keys["visual_marks"],
        keys["visual_grid"],
        keys["visual_role"],
    )
    result = []
    for chosen in design.validate(entry, entry.get(keys["target"]["design"]), registry, authoring):
        explicit = design.named_appearance(chosen, registry, authoring)
        objects = _chart_objects(chosen, layer) if chosen[choice["chart"]] else _grid_objects(chosen, layer) if chosen[choice["grid"]] else {}
        container = _container(chosen, layer)
        definition = design.authoring_definition(chosen[choice["visual"]], registry, authoring) if authoring is not None else None
        objects = native_authoring.native_objects(definition, objects)
        container = native_authoring.native_objects(definition, container, vocab["visual_config"]["container_objects"])
        for part, target in (("objects", objects), ("container", container)):
            for group, entries in explicit[part].items():
                pbir.merge_entries(target, group, deepcopy(entries))
        chart, grid = chosen[choice["chart"]], chosen[choice["grid"]]
        result.append(
            {
                styled["box"]: chosen[choice["box"]],
                styled["style"]: {
                    **{key: chosen[choice[key]] for key in ("preview_component", "unrepresented") if choice[key] in chosen},
                    **(
                        {"legend_binding": legend[role_keys["binding"]]}
                        if (legend := (chart or {}).get(chart_keys["legend"])) and role_keys["binding"] in legend
                        else {}
                    ),
                    "kind": chosen[choice["kind"]],
                    "visual": chosen[choice["visual"]],
                    "palette": [_colour(layer, sample) for sample in chosen[choice["palette"]]],
                    "objects": objects,
                    "container": container,
                    "gradient": chart[chart_keys["marks"]][marks_keys["gradient"]] if chart else False,
                    "heatmap": grid[grid_keys["heatmap"]] if grid else False,
                    "databars": _databars(grid, layer) if grid else [],
                },
            }
        )
    return result
