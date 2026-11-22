import re

from ..... import config
from .....core.report import slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

GROUP_KEYS = {"box", "surface", "items"}
SURFACE_KEYS = {"background", "border", "radius"}
TEXT_KEYS = {"id", "kind", "box", "alignment", "typography", "content"}
IMAGE_KEYS = {"id", "kind", "box", "logo"}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["headers"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            found.setdefault(tuple(item["box"]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def as_box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _contains(outer: tuple, inner: tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def remaining(entry: dict) -> list[dict]:
    names = entry.get("names", {})
    named = {as_box(names.get(key)) for key in ("title", "subtitle")} if isinstance(names, dict) else set()
    return [item for item in layer_elements(entry) if tuple(item["box"]) not in named]


def _sample(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = as_box(value)
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: header {name} box must lie within its measured group: {value} is not inside {list(parent)}")
    return list(box)


def _surface(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError(_messages()["surface"])
    radius = value["radius"]
    if type(radius) is not int or not 0 <= radius <= min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError("--design: header radius must be a whole number fitting within its group")
    return {"radius": radius, **{key: _sample(value[key], parent, key) for key in ("background", "border")}}


def _content(value: object) -> dict:
    if not isinstance(value, dict):
        raise ProjectError(_messages()["content"])
    if set(value) == {"text"}:
        if not isinstance(value["text"], str) or not value["text"].strip():
            raise ProjectError("--design: literal header text must be nonempty")
    elif set(value) == {"intent", "binding", "preview"}:
        if any(not isinstance(value[key], str) or not value[key].strip() for key in ("intent", "preview")):
            raise ProjectError("--design: dynamic header content requires descriptive intent and explicit sample preview text")
        if value["binding"] is not None and (not isinstance(value["binding"], str) or not value["binding"].strip()):
            raise ProjectError("--design: header binding is a measure name or null when unresolved")
    else:
        raise ProjectError(_messages()["content_keys"])
    return dict(value)


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    if not isinstance(value, dict) or value.get("kind") not in ("text", "image"):
        raise ProjectError("--design: a header child kind is text or image")
    keys = TEXT_KEYS if value["kind"] == "text" else IMAGE_KEYS
    if set(value) != keys:
        raise ProjectError(_messages()["child_keys"].format(kind=value["kind"], keys=config.listed(sorted(keys))))
    identity = value["id"]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity.casefold() in used:
        raise ProjectError("--design: header child ids must be unique identifiers starting with a letter")
    used.add(identity.casefold())
    box = _sample(value["box"], parent, "child")
    if box is None:
        raise ProjectError("--design: a header child needs a measured box")
    found = {"id": identity, "kind": value["kind"], "box": box}
    if value["kind"] == "image":
        if type(value["logo"]) is not bool:
            raise ProjectError("--design: a header image child states logo true for a company or product logo, or false for other artwork")
        return {**found, "logo": value["logo"]}
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(_messages()["alignment"])
    style = value["typography"]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(_messages()["typography"].format(problems=config.listed(problems)))
    if "color" in style:
        raise ProjectError("--design: header text colour is measured from its source box")
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: header text supports normal or bold weight and none or underline decoration")
    content = _content(value["content"])
    if "intent" in content and (style["transform"] != "none" or style["character_spacing"]):
        raise ProjectError("--design: dynamic header text requires transform none and empty character_spacing")
    return {
        **found,
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
        "content": content,
    }


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured header layer; set its regions and named text first")
    boxes = [tuple(item["box"]) for item in remaining(entry)]
    if given is None and not boxes:
        return []
    if not isinstance(given, list):
        raise ProjectError("--design for header is a list covering every element beyond its named title and subtitle")
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != GROUP_KEYS:
            raise ProjectError(_messages()["group_keys"])
        box = as_box(group["box"])
        if box is None or box not in boxes or box in found:
            why = (
                _design_messages()["named_twice"]
                if box in found
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(_messages()["group_box"].format(box=group[_records()["element"]["box"]], why=why))
        if not isinstance(group["items"], list) or not group["items"]:
            raise ProjectError("--design: every header group needs interpreted text or image children")
        found[box] = {"box": list(box), "surface": _surface(group["surface"], box), "items": [_item(item, box, used) for item in group["items"]]}
    if set(found) != set(boxes):
        raise ProjectError("--design: interpret every current header element beyond the named title and subtitle exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    measured = remaining(entry)
    return {
        "value": [{"box": list(item["box"]), "surface": {"background": None, "border": None, "radius": 0}, "items": []} for item in measured],
        "candidates": measured,
        "uncertainties": ["header_design"] if measured else [],
    }
