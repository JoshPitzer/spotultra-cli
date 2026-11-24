import re

from ... import config, datafiles
from . import controls, pbir, text_metrics
from .layout import Box


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["navigation"]


def _box(value: object, outer: tuple | None) -> bool:
    if not isinstance(value, list) or len(value) != 4 or any(type(n) is not int for n in value):
        return False
    left, top, right, bottom = value
    return left < right and top < bottom and (outer is None or (outer[0] <= left and outer[1] <= top and right <= outer[2] and bottom <= outer[3]))


def problems(value: object, outer: tuple | None) -> list[str]:
    texts, values = _texts(), config.data(*datafiles.REPORT_CONTROLS)
    keys, fields = values["navigation_keys"], values["state_keys"]
    if not isinstance(value, dict) or set(value) - {"label", "icon", "states", "selected_asset"} or not {"label", "icon", "states"} <= value.keys():
        return [texts["keys"]]
    errors = []
    label, icon, states = value["label"], value["icon"], value["states"]
    if label is None and icon is None:
        errors.append(texts["label_or_icon"])
    if label is not None and (
        not isinstance(label, dict)
        or set(label) != {keys["alignment"], keys["typography"], keys["box"]}
        or label[keys["alignment"]] not in pbir.names()["alignment_values"].values()
        or not _box(label[keys["box"]], outer)
        or not isinstance(label[keys["typography"]], dict)
    ):
        errors.append(texts["label"])
    if icon is not None and (
        not isinstance(icon, dict)
        or set(icon) != {keys["name"], keys["box"]}
        or icon[keys["name"]] not in controls.ICON_SHAPES
        or not _box(icon[keys["box"]], outer)
    ):
        errors.append(texts["icon"])
    if not isinstance(states, dict) or set(states) != set(values["item_states"].values()):
        errors.append(texts["states"])
    else:
        pattern = config.data(*datafiles.REPORT_PATTERNS)["hex_colour"]
        for name, state in states.items():
            if not isinstance(state, dict) or set(state) != set(fields.values()):
                errors.append(texts["state"].format(name=name))
                continue
            for key in (fields["fill"], fields["ink"], fields["outline"]):
                colour = state[key]
                if colour is None and key != fields["ink"]:
                    continue
                if not isinstance(colour, str) or not re.fullmatch(pattern, colour):
                    errors.append(texts["colour"].format(name=name, key=key))
            if type(state["radius"]) is not int or state["radius"] < 0:
                errors.append(texts["radius"].format(name=name))
    if "selected_asset" in value:
        asset = value["selected_asset"]
        if not isinstance(asset, str) or not asset or asset in (".", "..") or "/" in asset or "\\" in asset:
            errors.append(texts["selected_asset"])
    return errors


def _button_states() -> tuple:
    vocab = pbir.names()
    return tuple(vocab["selector_values"][name] for name in vocab["button_states"])


def _states(enabled: bool, properties: dict) -> list[dict]:
    vocab = pbir.names()
    entry, selector, identity = vocab["objects"]["properties"], vocab["objects"]["selector"], vocab["selector"]["id"]
    return [{entry: {vocab["properties"]["show"]: enabled}}, *({entry: properties.copy(), selector: {identity: state}} for state in _button_states())]


def _margins(box: Box, bounds: list, align: str) -> dict:
    vocab = pbir.names()
    props, aligned = vocab["properties"], vocab["alignment_values"]
    left, top, right, bottom = bounds
    offset = left + right - box.x - box.right
    vertical = top + bottom - box.y - box.bottom
    return {
        props["left_margin"]: left - box.x if align == aligned["left"] else max(0, offset) if align == aligned["center"] else 0,
        props["right_margin"]: box.right - right if align == aligned["right"] else max(0, -offset) if align == aligned["center"] else 0,
        props["top_margin"]: max(0, vertical),
        props["bottom_margin"]: max(0, -vertical),
    }


def _text_properties(caption: str, label: dict, icon: dict | None, ink: str, box: Box, fit: dict) -> dict:
    vocab = pbir.names()
    props, keys, written = vocab["properties"], vocab["text_style"], vocab["text_style_values"]
    style, align = label["typography"], label["alignment"]
    margins = _margins(box, label["box"], align)
    if icon:
        left, top, right, bottom = icon["box"]
        if right <= label["box"][0]:
            margins[props["left_margin"]] = max(margins[props["left_margin"]], right - box.x)
        elif left >= label["box"][2]:
            margins[props["right_margin"]] = max(margins[props["right_margin"]], box.right - left)
        elif bottom <= label["box"][1]:
            margins[props["top_margin"]] = max(margins[props["top_margin"]], bottom - box.y)
        elif top >= label["box"][3]:
            margins[props["bottom_margin"]] = max(margins[props["bottom_margin"]], box.bottom - top)
    available = box.width - margins[props["left_margin"]] - margins[props["right_margin"]]
    width = text_metrics.text_width(pbir.run(caption, style)[vocab["text_run"]["value"]], style, fit)
    size = pbir.points(style[keys["font_size"]]) * min(1, max(1, available) / max(1, width))
    return {
        props["font_family"]: style[keys["font_family"]],
        props["font_size"]: size,
        props["font_color"]: {vocab["fill"]["solid"]: ink},
        props["bold"]: style[keys["font_weight"]] in written["bold_weights"],
        props["italic"]: style.get(keys["font_style"]) in written["slanted"],
        props["underline"]: style.get(keys["text_decoration"]) == written["underline"],
        props["horizontal_alignment"]: align,
        props["vertical_alignment"]: vocab["vertical_alignment_values"]["middle"],
        **margins,
    }


def button(definition: dict, box: Box, caption: str, active: bool, fit: dict) -> tuple[dict, str | None]:
    vocab = pbir.names()
    objects, props, shapes = vocab["objects"], vocab["properties"], vocab["tile_shape_values"]
    entry, selector, identity = objects["properties"], objects["selector"], vocab["selector"]["id"]
    label, icon = definition["label"], definition["icon"]
    state = definition["states"]["selected" if active else "normal"]
    fill, ink, line, radius = (state[key] for key in ("fill", "ink", "outline", "radius"))
    shape = {props["tile_shape"]: shapes["rounded"] if radius else shapes["rectangle"], props["rectangle_rounded_curve"]: radius}
    text = _text_properties(caption, label, icon, ink, box, fit) if label else {}
    icon_style = {}
    if icon:
        left, top, right, bottom = icon["box"]
        centre = vocab["alignment_values"]["center"]
        icon_style = {
            props["shape_type"]: icon["name"],
            props["line_color"]: {vocab["fill"]["solid"]: ink},
            props["icon_size"]: min(right - left, bottom - top),
            props["placement"]: vocab["icon_values"]["placement"],
            props["horizontal_alignment"]: centre,
            props["vertical_alignment"]: vocab["vertical_alignment_values"]["middle"],
            **_margins(box, icon["box"], centre),
        }
    note = None
    font_size = vocab["text_style"]["font_size"]
    if label and text[props["font_size"]] < pbir.points(label["typography"][font_size]):
        note = _texts()["fitted"].format(caption=caption, size=text[props["font_size"]], source=label["typography"][font_size])
    return {
        "kind": config.data(*datafiles.REPORT_CONTROLS)["item_kinds"]["button"],
        "label": caption if label else None,
        "label_style": label["typography"] if label else {},
        "objects": {
            objects["text"]: _states(label is not None, text),
            objects["icon"]: _states(icon is not None, icon_style),
            objects["fill"]: _states(
                bool(fill) and not (active and definition.get("selected_asset")),
                {props["fill_color"]: {vocab["fill"]["solid"]: fill}, props["transparency"]: 0} if fill else {},
            ),
            objects["outline"]: _states(bool(line), {props["line_color"]: {vocab["fill"]["solid"]: line}, props["weight"]: 1} if line else {}),
            objects["shape"]: [{entry: shape}, *({entry: shape.copy(), selector: {identity: name}} for name in _button_states())],
        },
        "container": {
            **{name: [{entry: {props["show"]: False}}] for name in (objects[key] for key in ("border", "background", "drop_shadow", "visual_header", "title"))},
            objects["padding"]: [
                {entry: dict.fromkeys((props[key] for key in ("left", "right", "top", "bottom")), 0), selector: {identity: vocab["selector_values"]["default"]}}
            ],
        },
    }, note
