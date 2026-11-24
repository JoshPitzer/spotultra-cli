from ..... import config, datafiles
from .....core.design import elements
from .....core.report import pbir
from . import design

STATES = tuple(pbir.names()["selector_values"][name] for name in pbir.names()["button_states"])


def _glyph_colour(layer, box: list) -> str:
    keys = design.records()["element"]
    look = elements.look(layer, tuple(box))
    return look.get(keys["ink"], look[keys["fill"]])


def _states(properties: dict) -> list[dict]:
    names = pbir.names()
    objects = names["objects"]
    return [{objects["selector"]: {names["selector"]["id"]: state}, objects["properties"]: dict(properties)} for state in STATES]


def _margins(box: list, parent: list, alignment: str) -> dict:
    props, aligned = pbir.names()["properties"], pbir.names()["alignment_values"]
    centred = aligned["center"]
    left = box[0] - parent[0] if alignment == aligned["left"] else max(0, box[0] + box[2] - parent[0] - parent[2]) if alignment == centred else 0
    right = parent[2] - box[2] if alignment == aligned["right"] else max(0, parent[0] + parent[2] - box[0] - box[2]) if alignment == centred else 0
    down = box[1] + box[3] - parent[1] - parent[3]
    return {props["left_margin"]: left, props["right_margin"]: right, props["top_margin"]: max(0, down), props["bottom_margin"]: max(0, -down)}


def _button(item: dict, layer, label_style: dict) -> dict:
    keys, names = design.records(), pbir.names()
    item_keys, label_keys, icon_keys, element = keys["control_item"], keys["control_label"], keys["control_icon"], keys["element"]
    objects, props, style_keys, named = names["objects"], names["properties"], names["text_style"], names["text_style_values"]
    aligned, placements, solid = names["alignment_values"], names["icon_placement_values"], names["fill"]["solid"]
    entry, show = objects["properties"], props["show"]
    look = elements.look(layer, tuple(item[item_keys["box"]]))
    label, icon = item[item_keys["label"]], item[item_keys["icon"]]
    text = (
        {
            props["font_family"]: label_style[style_keys["font_family"]],
            props["font_size"]: pbir.points(label_style[style_keys["font_size"]]),
            props["font_color"]: {solid: label_style[style_keys["color"]]},
            props["bold"]: label_style[style_keys["font_weight"]] == named["bold"],
            props["italic"]: label_style[style_keys["font_style"]] in named["slanted"],
            props["underline"]: label_style[style_keys["text_decoration"]] == named["underline"],
            props["horizontal_alignment"]: label[label_keys["alignment"]],
            **_margins(label[label_keys["box"]], item[item_keys["box"]], label[label_keys["alignment"]]),
        }
        if label
        else {}
    )
    icon_props = {props["shape_type"]: names["icon_values"]["blank"], props["placement"]: placements["left"]}
    if icon:
        placement = icon[icon_keys["placement"]] if label else names["icon_values"]["placement"]
        alignment = (
            aligned["left"]
            if label and placement == placements["left"]
            else aligned["right"]
            if label and placement == placements["right"]
            else aligned["center"]
        )
        icon_props = {
            props["shape_type"]: icon[icon_keys["name"]],
            props["line_color"]: {solid: _glyph_colour(layer, icon[icon_keys["box"]])},
            props["line_weight"]: icon[icon_keys["weight"]],
            props["icon_size"]: float(icon[icon_keys["size"]]),
            props["placement"]: placement,
            props["horizontal_alignment"]: alignment,
            props["vertical_alignment"]: names["vertical_alignment_values"]["middle"],
            **_margins(icon[icon_keys["box"]], item[item_keys["box"]], alignment),
        }
    radius = item[item_keys["radius"]]
    shape = names["tile_shape_values"]["rectangle"] if radius == 0 else names["tile_shape_values"]["rounded"]
    outlined = bool(look.get(element["outline"]))
    return {
        objects["text"]: [{entry: {show: label is not None}}, *_states(text)],
        objects["icon"]: [{entry: {show: icon is not None}}, *_states(icon_props)],
        objects["fill"]: [{entry: {show: True}}, *_states({props["fill_color"]: {solid: look[element["fill"]]}, props["transparency"]: 0})],
        objects["outline"]: [
            {entry: {show: outlined}},
            *_states({props["line_color"]: {solid: look.get(element["outline"], look[element["fill"]])}, props["weight"]: 1, props["transparency"]: 0}),
        ],
        objects["shape"]: [
            {entry: {props["tile_shape"]: shape, props["rectangle_rounded_curve"]: radius}},
            *_states({props["tile_shape"]: shape, props["rectangle_rounded_curve"]: radius}),
        ],
    }


def materialize(entry: dict, layer) -> list[dict]:
    keys, names = design.records(), pbir.names()
    styled, group_keys, item_keys, label_keys, action_keys = (
        keys["style_record"],
        keys["control_design"],
        keys["control_item"],
        keys["control_label"],
        keys["control_action"],
    )
    objects, props, button = names["objects"], names["properties"], config.data(*datafiles.REPORT_CONTROLS)["item_kinds"]["button"]
    entry_key, show = objects["properties"], props["show"]
    chosen = design.validate(entry, entry.get(keys["target"]["design"]))
    groups = []
    for group in chosen:
        children = []
        for item in group[group_keys["items"]]:
            label = item[item_keys["label"]]
            action = item[item_keys["action"]] or {action_keys["intent"]: None, action_keys["binding"]: None}
            label_style = (
                {
                    names["text_style"]["color"]: _glyph_colour(layer, label[label_keys["box"]]),
                    **label[label_keys["typography"]],
                    "alignment": label[label_keys["alignment"]],
                }
                if label
                else {}
            )
            container = {
                objects["background"]: [{entry_key: {show: False}}],
                objects["border"]: [{entry_key: {show: False, props["radius"]: 0}}],
                objects["drop_shadow"]: [{entry_key: {show: item[item_keys["shadow"]]}}],
                objects["padding"]: [
                    {
                        objects["selector"]: {names["selector"]["id"]: names["selector_values"]["default"]},
                        entry_key: {props[side]: 0 for side in ("left", "top", "right", "bottom")},
                    }
                ],
                objects["title"]: [{entry_key: {show: False}}],
                objects["visual_header"]: [{entry_key: {show: False}}],
            }
            children.append(
                {
                    **{key: item[item_keys[key]] for key in ("id", "kind", "box", "state")},
                    "label": label[label_keys["text"]] if label else None,
                    "label_style": label_style,
                    "intent": action[action_keys["intent"]],
                    "binding": action[action_keys["binding"]],
                    "objects": _button(item, layer, label_style) if item[item_keys["kind"]] == button else {},
                    "container": container,
                }
            )
        groups.append({styled["box"]: list(group[group_keys["box"]]), styled["items"]: children})
    return groups
