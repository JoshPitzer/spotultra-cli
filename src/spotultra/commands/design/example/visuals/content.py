import math

from ..... import config
from .....core.report import slots
from .....errors import ProjectError
from . import samples

LEGEND_POSITIONS = ("Top", "TopCenter", "TopRight", "Left", "Right", "LeftCenter", "RightCenter", "Bottom", "BottomCenter", "BottomRight")
LABEL_POSITIONS = ("Auto", "InsideEnd", "OutsideEnd", "InsideCenter", "InsideBase", "Above", "Under")
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["visuals"]


def chart_appearance(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != {"marks", "axis", "legend", "labels"}:
        raise ProjectError("--design: chart appearance states marks, axis, legend and labels")
    marks = value["marks"]
    if not isinstance(marks, dict) or set(marks) != {"transparency", "border", "gradient"}:
        raise ProjectError("--design: chart marks state transparency, border and gradient")
    transparency = marks["transparency"]
    if type(transparency) not in (int, float) or not math.isfinite(transparency) or not 0 <= transparency <= 100:
        raise ProjectError("--design: chart mark transparency must be a number from zero to 100")
    if any(type(marks[key]) is not bool for key in ("border", "gradient")):
        raise ProjectError("--design: chart mark border and gradient are true or false")
    found = {"marks": dict(marks)}
    for key in ("axis", "legend", "labels"):
        role = value[key]
        if role is None:
            found[key] = None
            continue
        if key == "axis":
            found[key] = samples.text_role(role, parent, key)
            continue
        positions = LEGEND_POSITIONS if key == "legend" else LABEL_POSITIONS
        optional = {"binding"} if key == "legend" else set()
        if not isinstance(role, dict) or set(role) - optional != samples.ROLE_KEYS | {"position"} or role["position"] not in positions:
            raise ProjectError(_messages()["chart_role"].format(key=key, positions=config.listed(positions)))
        found[key] = {**samples.text_role({name: role[name] for name in samples.ROLE_KEYS}, parent, key), "position": role["position"]}
        if "binding" in role:
            if role["binding"] not in slots.LEGEND_BINDINGS:
                raise ProjectError(_messages()["legend_binding"].format(bindings=config.listed(slots.LEGEND_BINDINGS)))
            found[key]["binding"] = role["binding"]
    return found


def _columns(value: object, parent: tuple) -> list[dict]:
    if not isinstance(value, list):
        raise ProjectError("--design: grid columns is a list of displayed field indexes, types and optional data bars")
    found = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"index", "type", "databars"}:
            raise ProjectError("--design: each grid column states index, type and databars")
        index, kind = item["index"], item["type"]
        if type(index) is not int or index < 0 or index in found:
            raise ProjectError("--design: grid column indexes are unique whole numbers zero or above in displayed field order")
        if kind not in ("text", "number", "date"):
            raise ProjectError("--design: grid column type is text, number or date")
        bars = item["databars"]
        if bars is not None:
            if kind != "number":
                raise ProjectError("--design: data bars require a numeric grid column")
            if not isinstance(bars, dict) or set(bars) != {"positive", "negative", "axis", "hide_text", "reverse"}:
                raise ProjectError("--design: column data bars state positive, negative and axis samples, hide_text and reverse")
            if any(type(bars[key]) is not bool for key in ("hide_text", "reverse")):
                raise ProjectError("--design: column data-bar hide_text and reverse are true or false")
            positive = samples.sampled(bars["positive"], parent, "positive data bar")
            if positive is None:
                raise ProjectError("--design: data bars require a positive color sample")
            bars = {
                "positive": positive,
                **{key: samples.sampled(bars[key], parent, f"data-bar {key}") for key in ("negative", "axis")},
                **{key: bars[key] for key in ("hide_text", "reverse")},
            }
        found[index] = {"index": index, "type": kind, "databars": bars}
    return [found[index] for index in sorted(found)]


def grid_appearance(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != {"header", "values", "alternate", "total", "lines", "heatmap", "columns"}:
        raise ProjectError("--design: grid appearance states header, values, alternate, total, lines, heatmap and columns")
    if type(value["heatmap"]) is not bool:
        raise ProjectError("--design: grid heatmap is true or false")
    lines = value["lines"]
    if not isinstance(lines, dict) or set(lines) != {"horizontal", "vertical", "width"}:
        raise ProjectError("--design: grid lines state horizontal and vertical sample boxes or null, and width")
    width = lines["width"]
    if type(width) not in (int, float) or not math.isfinite(width) or width < 0:
        raise ProjectError("--design: grid line width must be a number zero or above")
    return {
        **{key: samples.text_role(value[key], parent, key, True) for key in ("header", "values")},
        "alternate": samples.sampled(value["alternate"], parent, "alternate"),
        "total": samples.text_role(value["total"], parent, "total", True) if value["total"] is not None else None,
        "lines": {"width": width, **{key: samples.sampled(lines[key], parent, f"{key} line") for key in ("horizontal", "vertical")}},
        "heatmap": value["heatmap"],
        "columns": _columns(value["columns"], parent),
    }
