import math

from ..... import config
from .....core.report import controls, pbir, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"
ITEM_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["control_item"].values())
LABEL_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["control_label"].values())
ICON_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["control_icon"].values())
IDENTIFIER = controls.IDENTIFIER


def records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["controls"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    keys = records()
    measured = {}
    for region in entry.get(keys["target"]["elements"], []):
        for item in region[keys["element_group"]["items"]]:
            measured.setdefault(tuple(item[keys["element"]["box"]]), item)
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
    keys, texts, vocab = records()["control_label"], messages(), pbir.names()
    style_keys, named = vocab["text_style"], vocab["text_style_values"]
    if not isinstance(value, dict) or set(value) != LABEL_KEYS or not isinstance(value[keys["text"]], str) or not value[keys["text"]].strip():
        raise ProjectError(texts["label_keys"])
    box = as_box(value[keys["box"]])
    if box is None or not _contains(parent, box):
        raise ProjectError(texts["label_box"].format(box=value[keys["box"]], parent=list(parent)))
    if value[keys["alignment"]] not in vocab["alignment_values"].values():
        raise ProjectError(texts["label_alignment"])
    style = value[keys["typography"]]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(texts["label_typography"].format(problems=config.listed(problems)))
    weights, decorations = (named["normal"], named["bold"]), (named["none"], named["underline"])
    if style[style_keys["font_weight"]] not in weights or style.get(style_keys["text_decoration"], named["none"]) not in decorations:
        raise ProjectError(texts["label_weight"])
    return {
        keys["text"]: value[keys["text"]],
        keys["box"]: list(box),
        keys["alignment"]: value[keys["alignment"]],
        keys["typography"]: {style_keys["font_style"]: named["normal"], style_keys["text_decoration"]: named["none"], **style},
    }


def _icon(value: object, parent: tuple) -> dict | None:
    if value is None:
        return None
    keys, texts, vocab = records()["control_icon"], messages(), pbir.names()
    if not isinstance(value, dict) or set(value) != ICON_KEYS:
        raise ProjectError(texts["icon_keys"])
    box = as_box(value[keys["box"]])
    if box is None or not _contains(parent, box):
        raise ProjectError(texts["icon_box"].format(box=value[keys["box"]], parent=list(parent)))
    if value[keys["name"]] not in controls.ICON_SHAPES:
        raise ProjectError(texts["icon"].format(shapes=config.listed(controls.ICON_SHAPES)))
    if not _number(value[keys["size"]], 0, above=True) or not _number(value[keys["weight"]], 0):
        raise ProjectError(texts["icon_size"])
    if value[keys["placement"]] not in (*vocab["icon_placement_values"].values(), vocab["icon_values"]["placement"]):
        raise ProjectError(texts["placement"])
    return {**value, keys["box"]: list(box)}


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    texts, keys, action_keys = messages(), records()["control_item"], records()["control_action"]
    values = config.data(*controls.VALUES_PATH)
    kinds, states = values["item_kinds"], values["item_states"]
    if not isinstance(value, dict) or set(value) != ITEM_KEYS:
        raise ProjectError(texts["item_keys"].format(keys=config.listed(sorted(ITEM_KEYS))))
    identity = value[keys["id"]]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity in used:
        raise ProjectError(texts["child_id"])
    used.add(identity)
    box = as_box(value[keys["box"]])
    if box is None or not _contains(parent, box):
        raise ProjectError(texts["child_box"].format(box=value[keys["box"]], parent=list(parent)))
    if value[keys["kind"]] not in (kinds["button"], kinds["text"]):
        raise ProjectError(texts["kind"])
    radius = value[keys["radius"]]
    if type(radius) is not int or radius < 0 or radius > min(box[2] - box[0], box[3] - box[1]) // 2:
        raise ProjectError(texts["radius"])
    if type(value[keys["shadow"]]) is not bool or value[keys["state"]] not in states.values():
        raise ProjectError(texts["shadow_state"])
    label, icon = _label(value[keys["label"]], box), _icon(value[keys["icon"]], box)
    action = value[keys["action"]]
    if value[keys["kind"]] == kinds["text"]:
        if label is None or icon is not None or action is not None or radius or value[keys["shadow"]] or value[keys["state"]] != states["normal"]:
            raise ProjectError(texts["text_control"])
    else:
        if label is None and icon is None:
            raise ProjectError(texts["button_face"])
        intent, binding = action_keys["intent"], action_keys["binding"]
        if not isinstance(action, dict) or set(action) != {intent, binding} or not isinstance(action[intent], str) or not action[intent].strip():
            raise ProjectError(texts["action"])
        problems = controls.binding_problems(action[binding])
        if problems:
            raise ProjectError(_design_messages()["problems"].format(problems=config.listed(problems)))
        action = {intent: action[intent], binding: dict(action[binding]) if action[binding] is not None else None}
    return {
        **{keys[name]: value[keys[name]] for name in ("id", "kind", "radius", "shadow", "state")},
        keys["box"]: list(box),
        keys["label"]: label,
        keys["icon"]: icon,
        keys["action"]: action,
    }


def validate(entry: dict, given: object) -> list[dict]:
    keys, texts = records(), messages()
    group_keys = keys["control_design"]
    if entry.get(keys["target"]["status"]) != keys["statuses"]["captured"]:
        raise ProjectError(texts["not_captured"])
    if not isinstance(given, list):
        raise ProjectError(texts["not_list"])
    boxes = [tuple(item[keys["element"]["box"]]) for item in layer_elements(entry)]
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != {group_keys["box"], group_keys["items"]}:
            raise ProjectError(texts["group_keys"])
        box = as_box(group[group_keys["box"]])
        if box is None or box not in boxes or box in found:
            why = (
                _design_messages()["named_twice"]
                if box in found
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(texts["outer_box"].format(box=group[group_keys["box"]], why=why))
        if not isinstance(group[group_keys["items"]], list) or not group[group_keys["items"]]:
            raise ProjectError(texts["no_items"])
        found[box] = {group_keys["box"]: list(box), group_keys["items"]: [_item(item, box, used) for item in group[group_keys["items"]]]}
    if set(found) != set(boxes):
        raise ProjectError(texts["coverage"])
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    keys = records()
    choice, group_keys = keys["design_choice"], keys["control_design"]
    measured = layer_elements(entry)
    return {
        choice["value"]: [{group_keys["box"]: list(item[keys["element"]["box"]]), group_keys["items"]: []} for item in measured],
        choice["candidates"]: measured,
        choice["uncertainties"]: ["control_design"],
    }
