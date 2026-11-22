import re

from ... import config
from . import controls, pbir, text_metrics
from .layout import Box

MESSAGES_PATH = ("messages", "core", "report.yaml")
_COLOUR = re.compile(r"#[a-fA-F0-9]{6}")
_BUTTON_STATES = ("default", "hover", "press", "disabled")


def _box(value: object, outer: tuple | None) -> bool:
    if not isinstance(value, list) or len(value) != 4 or any(type(n) is not int for n in value):
        return False
    left, top, right, bottom = value
    return left < right and top < bottom and (outer is None or (outer[0] <= left and outer[1] <= top and right <= outer[2] and bottom <= outer[3]))


def problems(value: object, outer: tuple | None) -> list[str]:
    if not isinstance(value, dict) or set(value) - {"label", "icon", "states", "selected_asset"} or not {"label", "icon", "states"} <= value.keys():
        return [config.data(*MESSAGES_PATH)["navigation"]["keys"]]
    errors = []
    label, icon, states = value["label"], value["icon"], value["states"]
    if label is None and icon is None:
        errors.append("navigation needs a label or icon")
    if label is not None and (
        not isinstance(label, dict)
        or set(label) != {"alignment", "typography", "box"}
        or label["alignment"] not in ("left", "center", "right")
        or not _box(label["box"], outer)
        or not isinstance(label["typography"], dict)
    ):
        errors.append(config.data(*MESSAGES_PATH)["navigation"]["label"])
    if icon is not None and (
        not isinstance(icon, dict) or set(icon) != {"name", "box"} or icon["name"] not in controls.ICON_SHAPES or not _box(icon["box"], outer)
    ):
        errors.append("navigation.icon needs a supported native icon name and a box inside its item")
    if not isinstance(states, dict) or set(states) != {"normal", "selected"}:
        errors.append("navigation.states needs normal and selected states")
    else:
        for name, state in states.items():
            if not isinstance(state, dict) or set(state) != {"fill", "ink", "outline", "radius"}:
                errors.append(config.data(*MESSAGES_PATH)["navigation"]["state"].format(name=name))
                continue
            for key in ("fill", "ink", "outline"):
                colour = state[key]
                if colour is None and key != "ink":
                    continue
                if not isinstance(colour, str) or not _COLOUR.fullmatch(colour):
                    errors.append(f"navigation.states.{name}.{key} must be a hex colour")
            if type(state["radius"]) is not int or state["radius"] < 0:
                errors.append(f"navigation.states.{name}.radius must be a nonnegative whole number")
    if "selected_asset" in value:
        asset = value["selected_asset"]
        if not isinstance(asset, str) or not asset or asset in (".", "..") or "/" in asset or "\\" in asset:
            errors.append("navigation.selected_asset must name an image in the template")
    return errors


def _states(enabled: bool, properties: dict) -> list[dict]:
    return [{"properties": {"show": enabled}}, *({"properties": properties.copy(), "selector": {"id": state}} for state in _BUTTON_STATES)]


def _margins(box: Box, bounds: list, align: str) -> dict:
    left, top, right, bottom = bounds
    offset = left + right - box.x - box.right
    vertical = top + bottom - box.y - box.bottom
    return {
        "leftMargin": left - box.x if align == "left" else max(0, offset) if align == "center" else 0,
        "rightMargin": box.right - right if align == "right" else max(0, -offset) if align == "center" else 0,
        "topMargin": max(0, vertical),
        "bottomMargin": max(0, -vertical),
    }


def _text_properties(caption: str, label: dict, icon: dict | None, ink: str, box: Box, fit: dict) -> dict:
    style, align = label["typography"], label["alignment"]
    margins = _margins(box, label["box"], align)
    if icon:
        left, top, right, bottom = icon["box"]
        if right <= label["box"][0]:
            margins["leftMargin"] = max(margins["leftMargin"], right - box.x)
        elif left >= label["box"][2]:
            margins["rightMargin"] = max(margins["rightMargin"], box.right - left)
        elif bottom <= label["box"][1]:
            margins["topMargin"] = max(margins["topMargin"], bottom - box.y)
        elif top >= label["box"][3]:
            margins["bottomMargin"] = max(margins["bottomMargin"], box.bottom - top)
    available = box.width - margins["leftMargin"] - margins["rightMargin"]
    width = text_metrics.text_width(pbir.run(caption, style)["value"], style, fit)
    size = pbir.points(style["fontSize"]) * min(1, max(1, available) / max(1, width))
    return {
        "fontFamily": style["fontFamily"],
        "fontSize": size,
        "fontColor": {"solid": ink},
        "bold": style["fontWeight"] in ("bold", "bolder", "600", "700", "800", "900"),
        "italic": style.get("fontStyle") in ("italic", "oblique"),
        "underline": style.get("textDecoration") == "underline",
        "horizontalAlignment": align,
        "verticalAlignment": "middle",
        **margins,
    }


def button(definition: dict, box: Box, caption: str, active: bool, fit: dict) -> tuple[dict, str | None]:
    label, icon = definition["label"], definition["icon"]
    state = definition["states"]["selected" if active else "normal"]
    fill, ink, line, radius = (state[key] for key in ("fill", "ink", "outline", "radius"))
    shape = {"tileShape": "rectangleRoundedByPixel" if radius else "rectangle", "rectangleRoundedCurve": radius}
    text = _text_properties(caption, label, icon, ink, box, fit) if label else {}
    icon_style = {}
    if icon:
        left, top, right, bottom = icon["box"]
        icon_style = {
            "shapeType": icon["name"],
            "lineColor": {"solid": ink},
            "iconSize": min(right - left, bottom - top),
            "placement": "custom",
            "horizontalAlignment": "center",
            "verticalAlignment": "middle",
            **_margins(box, icon["box"], "center"),
        }
    note = None
    if label and text["fontSize"] < pbir.points(label["typography"]["fontSize"]):
        note = (
            f"navigation label {caption!r} was fitted to {text['fontSize']:.1f}pt from {label['typography']['fontSize']}"
            "; widen its reviewed navigation item or shorten the page name to retain the source typography"
        )
    return {
        "kind": "button",
        "label": caption if label else None,
        "label_style": label["typography"] if label else {},
        "objects": {
            "text": _states(label is not None, text),
            "icon": _states(icon is not None, icon_style),
            "fill": _states(
                bool(fill) and not (active and definition.get("selected_asset")), {"fillColor": {"solid": fill}, "transparency": 0} if fill else {}
            ),
            "outline": _states(bool(line), {"lineColor": {"solid": line}, "weight": 1} if line else {}),
            "shape": [{"properties": shape}, *({"properties": shape.copy(), "selector": {"id": name}} for name in _BUTTON_STATES)],
        },
        "container": {
            **{name: [{"properties": {"show": False}}] for name in ("border", "background", "dropShadow", "visualHeader", "title")},
            "padding": [{"properties": dict.fromkeys(("left", "right", "top", "bottom"), 0), "selector": {"id": "default"}}],
        },
    }, note
