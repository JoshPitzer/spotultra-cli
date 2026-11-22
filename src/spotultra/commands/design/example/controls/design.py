import math
import re

from ..... import config
from .....core.report import controls, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

ITEM_KEYS = {"id", "kind", "box", "radius", "shadow", "state", "label", "icon", "action"}
LABEL_KEYS = {"text", "box", "alignment", "typography"}
ICON_KEYS = {"name", "box", "size", "placement", "weight"}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["controls"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    measured = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            measured.setdefault(tuple(item["box"]), item)
    return [measured[box] for box in slots.reading_order(list(measured))]


def as_box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _contains(outer: tuple, inner: tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _number(value: object, minimum: float, *, above: bool = False) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and (value > minimum if above else value >= minimum)


def _label(value: object, parent: tuple) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != LABEL_KEYS or not isinstance(value["text"], str) or not value["text"].strip():
        raise ProjectError(_messages()["label_keys"])
    box = as_box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: the control label box must lie within its child control: {value['box']} is not inside {list(parent)}")
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(_messages()["label_alignment"])
    style = value["typography"]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(_messages()["label_typography"].format(problems=config.listed(problems)))
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: controls support normal or bold weight and none or underline decoration")
    return {
        "text": value["text"],
        "box": list(box),
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
    }


def _icon(value: object, parent: tuple) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != ICON_KEYS:
        raise ProjectError(_messages()["icon_keys"])
    box = as_box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: the control icon box must lie within its child control: {value['box']} is not inside {list(parent)}")
    if value["name"] not in controls.ICON_SHAPES:
        raise ProjectError(_messages()["icon"].format(shapes=config.listed(controls.ICON_SHAPES)))
    if not _number(value["size"], 0, above=True) or not _number(value["weight"], 0):
        raise ProjectError("--design: icon size must be positive and weight must be zero or above")
    if value["placement"] not in ("left", "right", "above", "below", "custom"):
        raise ProjectError(_messages()["placement"])
    return {**value, "box": list(box)}


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != ITEM_KEYS:
        raise ProjectError(_messages()["item_keys"].format(keys=config.listed(sorted(ITEM_KEYS))))
    identity = value["id"]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity in used:
        raise ProjectError("--design: control child ids must be unique identifiers starting with a letter")
    used.add(identity)
    box = as_box(value["box"])
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: every child box must lie within its measured outer control: {value['box']} is not inside {list(parent)}")
    if value["kind"] not in ("button", "text"):
        raise ProjectError("--design: a control child kind is button or text")
    radius = value["radius"]
    if type(radius) is not int or radius < 0 or radius > min(box[2] - box[0], box[3] - box[1]) // 2:
        raise ProjectError("--design: control radius must be a whole number fitting within its child box")
    if type(value["shadow"]) is not bool or value["state"] not in ("normal", "selected"):
        raise ProjectError("--design: control shadow is true or false and state is normal or selected")
    label, icon = _label(value["label"], box), _icon(value["icon"], box)
    action = value["action"]
    if value["kind"] == "text":
        if label is None or icon is not None or action is not None or radius or value["shadow"] or value["state"] != "normal":
            raise ProjectError(_messages()["text_control"])
    else:
        if label is None and icon is None:
            raise ProjectError("--design: a button must show a label or an icon")
        if not isinstance(action, dict) or set(action) != {"intent", "binding"} or not isinstance(action["intent"], str) or not action["intent"].strip():
            raise ProjectError("--design: button action states a descriptive intent and an explicit binding or null")
        problems = controls.binding_problems(action["binding"])
        if problems:
            raise ProjectError(_design_messages()["problems"].format(problems=config.listed(problems)))
        action = {"intent": action["intent"], "binding": dict(action["binding"]) if action["binding"] is not None else None}
    return {
        **{key: value[key] for key in ("id", "kind", "radius", "shadow", "state")},
        "box": list(box),
        "label": label,
        "icon": icon,
        "action": action,
    }


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured controls layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for controls is a list of outer boxes with interpreted child items")
    boxes = [tuple(item["box"]) for item in layer_elements(entry)]
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != {"box", "items"}:
            raise ProjectError("--design: each outer control states exactly box and items")
        box = as_box(group["box"])
        if box is None or box not in boxes or box in found:
            why = (
                _design_messages()["named_twice"]
                if box in found
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(_messages()["outer_box"].format(box=group[_records()["element"]["box"]], why=why))
        if not isinstance(group["items"], list) or not group["items"]:
            raise ProjectError("--design: every outer control needs at least one interpreted child item")
        found[box] = {"box": list(box), "items": [_item(item, box, used) for item in group["items"]]}
    if set(found) != set(boxes):
        raise ProjectError("--design: state every current outer control exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    measured = layer_elements(entry)
    return {
        "value": [{"box": list(item["box"]), "items": []} for item in measured],
        "candidates": measured,
        "uncertainties": ["control_design"],
    }
