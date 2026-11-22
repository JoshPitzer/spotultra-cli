import math
import re

from ... import config
from . import controls

MESSAGES_PATH = ("messages", "core", "report.yaml")
TEXT_ROLES = ("status", "comparison_label", "comparison_value", "commentary")
ROLES = (*TEXT_ROLES, "progress", "decoration", "unsupported")
TEXT_KEYS = {"fontFamily", "fontSize", "fontColor", "bold", "italic", "underline", "horizontalAlignment"}
COLOR = re.compile(r"#[A-Fa-f0-9]{6}")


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
    size, color = value["fontSize"], value["fontColor"]
    return (
        isinstance(value["fontFamily"], str)
        and bool(value["fontFamily"].strip())
        and type(size) in (float, int)
        and math.isfinite(size)
        and size > 0
        and isinstance(color, dict)
        and set(color) == {"solid"}
        and _color(color["solid"])
        and all(type(value[k]) is bool for k in ("bold", "italic", "underline"))
        and value["horizontalAlignment"] in ("left", "center", "right")
    )


def problems(style: dict, outer: tuple | list | None = None) -> list[str]:
    if not any(key in style for key in ("components", "value_box", "label_box")):
        return []
    children = style.get("components")
    if not isinstance(children, list) or not children:
        return ["figure.components must be a nonempty list for a composite card"]
    out = []
    for key in ("value_box", "label_box"):
        if key == "label_box" and key in style and style[key] is None:
            continue
        bounds = box(style.get(key))
        if bounds is None or (outer is not None and not contains(outer, bounds)):
            out.append(f"figure.{key} needs a valid box inside its card")
    ids = set()
    for index, child in enumerate(children):
        where = f"figure.components[{index}]"
        if not isinstance(child, dict) or child.get("role") not in ROLES:
            out.append(f"{where} needs a supported role")
            continue
        role, identity = child["role"], child.get("id")
        keys = {"role", "id", "box"}
        if role in TEXT_ROLES:
            keys.add("text")
            if not _text(child.get("text")):
                out.append(f"{where}.text must contain valid native figure typography")
        if role in ("status", "progress", "decoration"):
            keys.add("fill")
            if not _color(child.get("fill")):
                out.append(f"{where}.fill must be a colour")
        if role == "progress":
            keys.add("track")
            if not _color(child.get("track")):
                out.append(f"{where}.track must be a colour")
        if role == "unsupported":
            keys.add("reason")
            if not isinstance(child.get("reason"), str) or not child["reason"].strip():
                out.append(f"{where}.reason must explain the unsupported feature")
        bounds = box(child.get("box"))
        if bounds is None or (outer is not None and not contains(outer, bounds)):
            out.append(f"{where}.box must lie inside the figure")
        if role == "status":
            keys.add("radius")
            radius = child.get("radius")
            if type(radius) is not int or radius < 0 or (bounds and radius > min(bounds[2] - bounds[0], bounds[3] - bounds[1]) // 2):
                out.append(f"{where}.radius must fit inside the status surface")
        if set(child) != keys:
            out.append(config.data(*MESSAGES_PATH)["figure_components"]["requires"].format(where=where, keys=config.listed(sorted(keys))))
        if not isinstance(identity, str) or not controls.IDENTIFIER.fullmatch(identity) or identity in ids:
            out.append(f"{where}.id must be a unique identifier within its card")
        else:
            ids.add(identity)
    return out
