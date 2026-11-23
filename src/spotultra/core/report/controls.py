import re
from urllib.parse import urlsplit

from ... import config

MESSAGES_PATH = ("messages", "core", "report.yaml")
VALUES_PATH = ("report", "controls.yaml")
HEADERS_PATH = ("report", "headers.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")
BINDING_TYPES = tuple(config.data(*VALUES_PATH)["binding_types"].values())
ICON_SHAPES = tuple(config.data(*PBIR_PATH)["icon_values"]["shapes"])
ITEM_KEYS = set(config.data(*VALUES_PATH)["item_keys"])
IDENTIFIER = re.compile(config.data(*HEADERS_PATH)["identifier"])


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["controls"]


def binding_problems(value: object) -> list[str]:
    if value is None:
        return []
    texts, values = _texts(), config.data(*VALUES_PATH)
    spec = config.data(*SPEC_KEYS_PATH)["report.yaml"]
    type_key, target_key = spec["binding_type"], spec["binding_target"]
    if not isinstance(value, dict) or value.get(type_key) not in BINDING_TYPES:
        return [texts["binding_type"].format(types=config.listed(BINDING_TYPES))]
    types = values["binding_types"]
    targeted = value[type_key] in [types[name] for name in values["targeted_bindings"]]
    if set(value) != ({type_key, target_key} if targeted else {type_key}):
        return [texts["binding_keys"]]
    if targeted and (not isinstance(value[target_key], str) or not value[target_key].strip()):
        return [texts["target"]]
    if value[type_key] == types["url"]:
        try:
            target = urlsplit(value[target_key])
        except ValueError:
            return [texts["url_valid"]]
        if target.scheme.lower() not in values["url_schemes"] or not target.netloc:
            return [texts["url_scheme"]]
    return []


def definition_problems(value: object, outer: list | tuple | None = None) -> list[str]:
    texts, messages = _texts(), config.data(*MESSAGES_PATH)
    if not isinstance(value, dict) or set(value) != {"items"} or not isinstance(value["items"], list) or not value["items"]:
        return [texts["items"]]
    values = config.data(*VALUES_PATH)
    kinds = values["item_kinds"]
    out, seen = [], set()
    for index, item in enumerate(value["items"]):
        where = texts["item"].format(index=index)
        if not isinstance(item, dict) or set(item) != ITEM_KEYS:
            out.append(messages["items"]["must_contain"].format(where=where, keys=config.listed(sorted(ITEM_KEYS))))
            continue
        identity = item["id"]
        if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity):
            out.append(messages["items"]["id"].format(where=where))
        elif identity in seen:
            out.append(messages["headers"]["unique"].format(where=where))
        else:
            seen.add(identity)
        if item["kind"] not in kinds.values():
            out.append(texts["kind"].format(where=where))
        box = item["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(number) is not int for number in box) or box[0] >= box[2] or box[1] >= box[3]:
            out.append(texts["box"].format(where=where))
        elif outer is not None and not (outer[0] <= box[0] < box[2] <= outer[2] and outer[1] <= box[1] < box[3] <= outer[3]):
            out.append(texts["inside"].format(where=where))
        if item["label"] is not None and not isinstance(item["label"], str):
            out.append(texts["label"].format(where=where))
        if item["kind"] == kinds["text"] and not isinstance(item["label"], str):
            out.append(texts["label_required"].format(where=where))
        if item["state"] not in values["item_states"].values():
            out.append(texts["state"].format(where=where))
        if item["intent"] is not None and (not isinstance(item["intent"], str) or not item["intent"].strip()):
            out.append(texts["intent"].format(where=where))
        if item["kind"] == kinds["text"] and item["binding"] is not None:
            out.append(texts["binding"].format(where=where))
        out += [messages["headers"]["problem"].format(where=where, problem=problem) for problem in binding_problems(item["binding"])]
        for key in ("label_style", "objects", "container"):
            if not isinstance(item[key], dict):
                out.append(texts["mapping"].format(where=where, key=key))
    return out
