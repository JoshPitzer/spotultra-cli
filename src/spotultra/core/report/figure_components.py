import math
import re

from ... import config
from . import controls

MESSAGES_PATH = ("messages", "core", "report.yaml")
VALUES_PATH = ("report", "figures.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
PATTERNS_PATH = ("report", "patterns.yaml")


def _roles(group: str) -> tuple:
    values = config.data(*VALUES_PATH)
    return tuple(values["roles"][name] for name in values[group])


TEXT_ROLES = _roles("text_roles")
ROLES = tuple(config.data(*VALUES_PATH)["roles"].values())
TEXT_KEYS = {
    config.data(*PBIR_PATH)["properties"][name] for name in ("font_family", "font_size", "font_color", "bold", "italic", "underline", "horizontal_alignment")
}
COLOR = re.compile(config.data(*PATTERNS_PATH)["hex_colour"])


def box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def contains(outer: tuple | list, inner: tuple | list) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _color(value) -> bool:
    return isinstance(value, str) and COLOR.fullmatch(value) is not None


def _text(value) -> bool:
    if not isinstance(value, dict) or set(value) != TEXT_KEYS:
        return False
    vocab = config.data(*PBIR_PATH)
    props = vocab["properties"]
    size, color = value[props["font_size"]], value[props["font_color"]]
    return (
        isinstance(value[props["font_family"]], str)
        and bool(value[props["font_family"]].strip())
        and type(size) in (float, int)
        and math.isfinite(size)
        and size > 0
        and isinstance(color, dict)
        and set(color) == {vocab["fill"]["solid"]}
        and _color(color[vocab["fill"]["solid"]])
        and all(type(value[props[k]]) is bool for k in ("bold", "italic", "underline"))
        and value[props["horizontal_alignment"]] in vocab["alignment_values"].values()
    )


def problems(style: dict, outer: tuple | list | None = None) -> list[str]:
    if not any(key in style for key in ("components", "value_box", "label_box")):
        return []
    texts, roles = config.data(*MESSAGES_PATH)["figure_components"], config.data(*VALUES_PATH)["roles"]
    children = style.get("components")
    if not isinstance(children, list) or not children:
        return [texts["components"]]
    out = []
    for key in ("value_box", "label_box"):
        if key == "label_box" and key in style and style[key] is None:
            continue
        bounds = box(style.get(key))
        if bounds is None or (outer is not None and not contains(outer, bounds)):
            out.append(texts["card_box"].format(key=key))
    ids = set()
    for index, child in enumerate(children):
        where = texts["component"].format(index=index)
        if not isinstance(child, dict) or child.get("role") not in ROLES:
            out.append(texts["role"].format(where=where))
            continue
        role, identity = child["role"], child.get("id")
        keys = {"role", "id", "box"}
        if role in TEXT_ROLES:
            keys.add("text")
            if not _text(child.get("text")):
                out.append(texts["text"].format(where=where))
        if role in _roles("filled_roles"):
            keys.add("fill")
            if not _color(child.get("fill")):
                out.append(texts["fill"].format(where=where))
        if role == roles["progress"]:
            keys.add("track")
            if not _color(child.get("track")):
                out.append(texts["track"].format(where=where))
        if role == roles["unsupported"]:
            keys.add("reason")
            if not isinstance(child.get("reason"), str) or not child["reason"].strip():
                out.append(texts["reason"].format(where=where))
        bounds = box(child.get("box"))
        if bounds is None or (outer is not None and not contains(outer, bounds)):
            out.append(texts["box"].format(where=where))
        if role == roles["status"]:
            keys.add("radius")
            radius = child.get("radius")
            if type(radius) is not int or radius < 0 or (bounds and radius > min(bounds[2] - bounds[0], bounds[3] - bounds[1]) // 2):
                out.append(texts["radius"].format(where=where))
        if set(child) != keys:
            out.append(texts["requires"].format(where=where, keys=config.listed(sorted(keys))))
        if not isinstance(identity, str) or not controls.IDENTIFIER.fullmatch(identity) or identity in ids:
            out.append(texts["id"].format(where=where))
        else:
            ids.add(identity)
    return out
