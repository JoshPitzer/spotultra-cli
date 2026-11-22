import math

from ..... import config
from .....core.design import shades
from .....core.report import slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

ROLE_KEYS = {"box", "alignment", "typography"}
SURFACE_KEYS = {"background", "border", "radius", "shadow", "padding"}
SHADOW_KEYS = {"evidence", "position", "color", "angle", "blur", "distance", "spread", "transparency"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["visuals"]


def panels(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            found.setdefault(tuple(item["box"]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def boxed(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def sampled(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = boxed(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(f"--design: visual {name} box must lie within its measured panel: {value} is not inside {list(parent)}")
    return list(box)


def outlined(value: object, parent: tuple, name: str) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"edges", "color", "width"}:
        raise ProjectError(f"--design: {name} outline states edges, color sample and width, or null when absent")
    edges = value["edges"]
    supported = ("top", "bottom", "left", "right")
    if not isinstance(edges, list) or not edges or any(edge not in supported for edge in edges) or len(set(edges)) != len(edges):
        raise ProjectError("--design: outline edges are a nonempty unique list of top, bottom, left and right")
    width = value["width"]
    if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        raise ProjectError("--design: a visible outline width is a finite number above zero")
    sample = sampled(value["color"], parent, f"{name} outline color")
    if sample is None:
        raise ProjectError("--design: a visible outline requires a color sample box")
    return {"edges": [edge for edge in supported if edge in edges], "color": sample, "width": width}


def text_role(value: object, parent: tuple, name: str, background: bool = False) -> dict:
    keys = ROLE_KEYS | ({"background", "outline"} if background else set())
    if not isinstance(value, dict) or set(value) != keys:
        raise ProjectError(_messages()["role_keys"].format(name=name, keys=config.listed(sorted(keys))))
    box = sampled(value["box"], parent, name)
    if box is None:
        raise ProjectError(f"--design: visual {name} needs a text box")
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(f"--design: visual {name} alignment is left, center or right")
    style = value["typography"]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(_messages()["typography"].format(name=name, problems=config.listed(problems)))
    if "color" in style:
        raise ProjectError(f"--design: visual {name} colour is measured from its text box")
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: native visual text supports normal or bold weight and none or underline decoration")
    if style["transform"] != "none" or style["character_spacing"]:
        raise ProjectError("--design: dynamic visual text requires transform none and empty character_spacing")
    return {
        "box": box,
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
        **(
            {"background": sampled(value["background"], parent, f"{name} background"), "outline": outlined(value["outline"], parent, name)}
            if background
            else {}
        ),
    }


def shadowed(value: object, size=None):
    if value is False:
        return False
    if not isinstance(value, dict) or set(value) != SHADOW_KEYS:
        raise ProjectError(
            "--design: visual shadow is false when absent or uncertain; a visible shadow requires "
            "evidence, position, color, angle, blur, distance, spread and transparency"
        )
    evidence = boxed(value["evidence"])
    if evidence is None or min(evidence) < 0 or (size and (evidence[2] > size[0] or evidence[3] > size[1])):
        raise ProjectError("--design: shadow evidence must be a measured source box within the canvas")
    if value["position"] not in ("Outer", "Inner"):
        raise ProjectError("--design: shadow position is Outer or Inner")
    for key in ("angle", "blur", "distance", "spread", "transparency"):
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
            raise ProjectError(f"--design: shadow {key} must be a finite number zero or above")
    if value["angle"] > 360 or value["transparency"] >= 100:
        raise ProjectError("--design: shadow angle is zero to 360 and transparency is zero to less than 100; use false for an invisible shadow")
    if not isinstance(value["color"], str):
        raise ProjectError("--design: shadow color must be a ruler-reviewed #RRGGBB colour")
    try:
        color = shades.hex_colour(shades.parse_colour(value["color"]))
    except ProjectError as error:
        raise ProjectError(f"--design: shadow color: {error}") from None
    return {**value, "evidence": list(evidence), "color": color}


def panel_surface(value: object, parent: tuple, size=None) -> dict:
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError("--design: visual surface states background, border, radius, shadow and padding")
    if any(type(value[key]) is not int or value[key] < 0 for key in ("radius", "padding")):
        raise ProjectError("--design: visual radius and padding are whole numbers zero or above")
    if value["radius"] > min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError("--design: visual radius must fit within its panel")
    return {
        "background": sampled(value["background"], parent, "background"),
        "border": sampled(value["border"], parent, "border"),
        **{key: value[key] for key in ("radius", "padding")},
        "shadow": shadowed(value["shadow"], size),
    }
