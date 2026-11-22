import re
from urllib.parse import urlsplit

from ... import config

MESSAGES_PATH = ("messages", "core", "report.yaml")
BINDING_TYPES = ("clear_slicers", "apply_slicers", "back", "page", "bookmark", "url")
ICON_SHAPES = (
    "information",
    "reset",
    "back",
    "help",
    "leftArrow",
    "rightArrow",
    "upArrow",
    "downArrow",
    "blank",
    "bookmarks",
    "applyAllSlicers",
    "clearAllSlicers",
)
ITEM_KEYS = {"id", "kind", "box", "label", "label_style", "state", "intent", "binding", "objects", "container"}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def binding_problems(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, dict) or value.get("type") not in BINDING_TYPES:
        return [config.data(*MESSAGES_PATH)["controls"]["binding_type"].format(types=config.listed(BINDING_TYPES))]
    targeted = value["type"] in ("page", "bookmark", "url")
    if set(value) != ({"type", "target"} if targeted else {"type"}):
        return ["binding must contain its type and only the target that type requires"]
    if targeted and (not isinstance(value["target"], str) or not value["target"].strip()):
        return ["binding target must be a nonempty string"]
    if value["type"] == "url":
        try:
            target = urlsplit(value["target"])
        except ValueError:
            return ["URL binding target must be a valid HTTP or HTTPS URL"]
        if target.scheme.lower() not in ("http", "https") or not target.netloc:
            return ["URL binding target must be an HTTP or HTTPS URL"]
    return []


def definition_problems(value: object, outer: list | tuple | None = None) -> list[str]:
    if not isinstance(value, dict) or set(value) != {"items"} or not isinstance(value["items"], list) or not value["items"]:
        return ["control must contain a nonempty items list"]
    out, seen = [], set()
    for index, item in enumerate(value["items"]):
        where = f"control.items[{index}]"
        if not isinstance(item, dict) or set(item) != ITEM_KEYS:
            out.append(config.data(*MESSAGES_PATH)["items"]["must_contain"].format(where=where, keys=config.listed(sorted(ITEM_KEYS))))
            continue
        identity = item["id"]
        if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity):
            out.append(f"{where}.id must start with a letter and contain only letters, numbers, underscores or hyphens")
        elif identity in seen:
            out.append(f"{where}.id must be unique")
        else:
            seen.add(identity)
        if item["kind"] not in ("button", "text"):
            out.append(f"{where}.kind must be button or text")
        box = item["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(number) is not int for number in box) or box[0] >= box[2] or box[1] >= box[3]:
            out.append(f"{where}.box must have four whole pixel coordinates with positive width and height")
        elif outer is not None and not (outer[0] <= box[0] < box[2] <= outer[2] and outer[1] <= box[1] < box[3] <= outer[3]):
            out.append(f"{where}.box must lie inside its outer control slot")
        if item["label"] is not None and not isinstance(item["label"], str):
            out.append(f"{where}.label must be text or null")
        if item["kind"] == "text" and not isinstance(item["label"], str):
            out.append(f"{where}.label is required for a text item")
        if item["state"] not in ("normal", "selected"):
            out.append(f"{where}.state must be normal or selected")
        if item["intent"] is not None and (not isinstance(item["intent"], str) or not item["intent"].strip()):
            out.append(f"{where}.intent must be descriptive text or null")
        if item["kind"] == "text" and item["binding"] is not None:
            out.append(f"{where}.binding belongs only to buttons")
        out += [f"{where}.{problem}" for problem in binding_problems(item["binding"])]
        for key in ("label_style", "objects", "container"):
            if not isinstance(item[key], dict):
                out.append(f"{where}.{key} must be a mapping")
    return out
