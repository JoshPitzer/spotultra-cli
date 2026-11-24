from .....core.design import elements
from .....core.report import pbir
from . import design


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    names = pbir.names()
    objects = names["objects"]
    return [{objects["properties"]: properties, **({objects["selector"]: {names["selector"]["id"]: names["selector_values"]["default"]}} if state else {})}]


def _colour(layer, box: list, *, stroke: bool = False) -> str:
    keys = design.records()["element"]
    look = elements.look(layer, tuple(box))
    return look.get(keys["outline"], look.get(keys["ink"], look[keys["fill"]])) if stroke else look[keys["fill"]]


def _text(role: dict, layer, *, advanced: bool = False) -> dict:
    keys, names = design.records(), pbir.names()
    role_keys, element = keys["slicer_role"], keys["element"]
    props, style_keys, named = names["properties"], names["text_style"], names["text_style_values"]
    style = role[role_keys["typography"]]
    look = elements.look(layer, tuple(role[role_keys["box"]]))
    return {
        props["font_family"]: style[style_keys["font_family"]],
        props["font_size"] if advanced else props["text_size"]: pbir.points(style[style_keys["font_size"]]),
        props["font_color"]: {names["fill"]["solid"]: look.get(element["ink"], look[element["fill"]])},
        props["bold"]: style[style_keys["font_weight"]] == named["bold"],
        props["italic"]: style[style_keys["font_style"]] in named["slanted"],
        props["underline"]: style[style_keys["text_decoration"]] == named["underline"],
        **({props["horizontal_alignment"]: role[role_keys["alignment"]]} if advanced else {}),
    }


def materialize(entry: dict, layer, modes: dict) -> list[dict]:
    keys, names = design.records(), pbir.names()
    choice, surface_keys, items_keys, role_keys, element = (
        keys["slicer_design"],
        keys["slicer_surface"],
        keys["slicer_items"],
        keys["slicer_role"],
        keys["element"],
    )
    layout_keys, slider_keys, styled = keys["slicer_layout"], keys["slicer_slider"], keys["style_record"]
    named, props, solid, shapes = names["objects"], names["properties"], names["fill"]["solid"], names["tile_shape_values"]
    show = props["show"]
    found = []
    for chosen in design.validate(entry, entry.get(keys["target"]["design"]), modes):
        _, advanced = design.resolved_mode(chosen[choice["mode"]], modes)
        surface, header, items = (chosen[choice[key]] for key in ("surface", "header", "items"))
        container = _container(surface, surface_keys, layer, named, props, show, solid)
        look = elements.look(layer, tuple(items[items_keys["box"]]))
        outline = element["outline"]
        if advanced:
            objects = _advanced_objects(
                chosen, choice, items, items_keys, header, container, layer, look, element, outline, named, names, props, show, solid, layout_keys, shapes
            )
        else:
            objects = _basic_objects(
                chosen, choice, items, items_keys, header, role_keys, layer, look, element, outline, named, props, show, solid, slider_keys
            )
        _append_style(found, chosen, choice, styled, advanced, header, role_keys, items, items_keys, layer, objects, container, named, show)
    return found


def _container(surface, surface_keys, layer, named, props, show, solid) -> dict:
    background = _colour(layer, surface[surface_keys["background"]]) if surface[surface_keys["background"]] else None
    border = _colour(layer, surface[surface_keys["border"]], stroke=True) if surface[surface_keys["border"]] else None
    container = {
        named["background"]: _entry(
            {show: background is not None, props["transparency"]: 0 if background else 100, **({props["color"]: {solid: background}} if background else {})}
        ),
        named["border"]: _entry(
            {show: border is not None, props["radius"]: surface[surface_keys["radius"]], **({props["color"]: {solid: border}} if border else {})}
        ),
        named["drop_shadow"]: _entry({show: surface[surface_keys["shadow"]]}),
        named["padding"]: _entry({props[side]: surface[surface_keys["padding"]] for side in ("left", "top", "right", "bottom")}),
        named["title"]: _entry({show: False}),
    }
    return container


def _advanced_objects(
    chosen, choice, items, items_keys, header, container, layer, look, element, outline, named, names, props, show, solid, layout_keys, shapes
) -> dict:
    radius, grid = items[items_keys["radius"]], chosen[choice["layout"]]
    objects = {
        named["layout"]: _entry(
            {
                props["orientation"]: names["tile_layout_values"]["orientation"],
                props["row_count"]: grid[layout_keys["rows"]],
                props["column_count"]: grid[layout_keys["columns"]],
                props["cell_padding"]: grid[layout_keys["gap"]],
                props["background_show"]: False,
            }
        ),
        named["value"]: _entry(_text(items[items_keys["text"]], layer, advanced=True), state=True),
        named["fill_custom"]: _entry({show: True, props["fill_color"]: {solid: look[element["fill"]]}, props["transparency"]: 0}, state=True),
        named["outline"]: _entry(
            {show: bool(look.get(outline)), **({props["line_color"]: {solid: look[outline]}} if look.get(outline) else {})},
            state=True,
        ),
        named["shape_custom_rectangle"]: _entry(
            {props["tile_shape"]: shapes["rectangle"] if radius == 0 else shapes["rounded"], props["rectangle_rounded_curve"]: radius}
        ),
    }
    if header:
        container[named["title"]] = _entry(
            {
                show: True,
                **{(props["alignment"] if key == props["horizontal_alignment"] else key): value for key, value in _text(header, layer, advanced=True).items()},
            }
        )
    return objects


def _basic_objects(chosen, choice, items, items_keys, header, role_keys, layer, look, element, outline, named, props, show, solid, slider_keys) -> dict:
    item_text = _text(items[items_keys["text"]], layer)
    objects = {
        named["header"]: _entry(
            {
                show: header is not None,
                props["outline_style"]: 0,
                **({**_text(header, layer), props["background"]: {solid: _colour(layer, header[role_keys["box"]])}} if header else {}),
            }
        ),
        named["items"]: _entry({**item_text, props["background"]: {solid: look[element["fill"]]}, props["padding"]: 0}),
        named["date"]: _entry({**item_text, props["background"]: {solid: look[element["fill"]]}}),
        named["numeric_input_style"]: _entry({**item_text, props["background"]: {solid: look[element["fill"]]}}),
        named["dropdown"]: _entry(
            {
                props["border_radius"]: items[items_keys["radius"]],
                props["border_individual_corners"]: False,
                props["icon_color"]: item_text[props["font_color"]],
                **({props["border_color"]: {solid: look[outline]}} if look.get(outline) else {}),
            }
        ),
        named["general"]: _entry(
            {
                props["outline_weight"]: 1 if look.get(outline) else 0,
                **({props["outline_color"]: {solid: look[outline]}} if look.get(outline) else {}),
            }
        ),
        named["slider"]: _entry({show: chosen[choice["slider"]] is not None}),
    }
    if chosen[choice["slider"]]:
        colour = _colour(layer, chosen[choice["slider"]][slider_keys["box"]])
        slider = (props["color"], props["handle_fill_color"], props["handle_border_color"], props["secondary_line_color"])
        objects[named["slider"]] = _entry({show: True, **{key: {solid: colour} for key in slider}})
    return objects


def _append_style(found, chosen, choice, styled, advanced, header, role_keys, items, items_keys, layer, objects, container, named, show) -> None:
    label = None if advanced or not header or not _beside(header[role_keys["box"]], items[items_keys["box"]]) else _label(header, items, layer)
    if label:
        objects[named["header"]] = _entry({show: False})
    found.append(
        {
            styled["box"]: list(chosen[choice["box"]]),
            styled["style"]: {
                **{key: chosen[choice[key]] for key in ("mode", "field_type") if chosen[choice[key]] is not None},
                "objects": objects,
                "container": container,
                **({"label": label} if label else {}),
            },
        }
    )


def _beside(header: list, items: list) -> bool:
    return (header[2] <= items[0] or items[2] <= header[0]) and header[1] < items[3] and items[1] < header[3]


def _label(header: dict, items: dict, layer) -> dict:
    keys, names = design.records(), pbir.names()
    role_keys, style_keys = keys["slicer_role"], names["text_style"]
    text, style = _text(header, layer), header[role_keys["typography"]]
    return {
        "box": list(header[role_keys["box"]]),
        "input": list(items[keys["slicer_items"]["box"]]),
        "style": {
            style_keys["font_family"]: style[style_keys["font_family"]],
            style_keys["font_size"]: style[style_keys["font_size"]],
            style_keys["color"]: text[names["properties"]["font_color"]][names["fill"]["solid"]],
            style_keys["font_weight"]: style[style_keys["font_weight"]],
            style_keys["font_style"]: style[style_keys["font_style"]],
            style_keys["text_decoration"]: style[style_keys["text_decoration"]],
            "alignment": header[role_keys["alignment"]],
        },
    }
