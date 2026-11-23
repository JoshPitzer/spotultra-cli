import hashlib
import json

from .....core.report import slots
from .....core.report.template import objects as template_objects
from .....errors import ProjectError
from . import design


def fingerprint(entry: dict) -> str:
    keys = design.records()
    element = keys["element"]
    looked = (element["box"], element["fill"], element["around"], element["outline"], element["ink"])
    measured = [
        {
            **{key: item[key] for key in looked if key in item},
            "parts": [{key: part[key] for key in looked if key in part} for part in item.get(element["parts"], [])],
        }
        for item in design.layer_elements(entry)
    ]
    source = {"design": entry.get(keys["target"]["design"]), "elements": measured}
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict, modes: dict) -> list[str]:
    keys, texts = design.records(), design.messages()
    target, styled, choice = keys["target"], keys["style_record"], keys["slicer_design"]
    if entry.get(target["status"]) != keys["statuses"]["captured"]:
        return []
    try:
        chosen = design.validate(entry, entry.get(target["design"]), modes)
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get(target["slicer_styles_source"]) != fingerprint(entry):
        out.append(texts["styles_stale"])
    records = entry.get(target["slicer_styles"])
    if not isinstance(records, list):
        return [*out, texts["styles_list"]]
    expected = {tuple(item[choice["box"]]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {styled["box"], styled["style"]} or design.as_box(item[styled["box"]]) not in expected:
            out.append(texts["styles_box"])
            continue
        box = tuple(item[styled["box"]])
        if box in seen:
            out.append(texts["styles_once"])
        seen.add(box)
        style = item[styled["style"]]
        if not isinstance(style, dict) or not {"objects", "container"} <= set(style) or set(style) - set(slots.SLICER_KEYS):
            out.append(texts["styles_keys"])
            continue
        if any(style.get(key) != expected[box][choice[key]] for key in ("mode", "field_type")):
            out.append(texts["styles_mode"])
        for part in ("objects", "container"):
            out += template_objects.object_problems(texts["styles_part"].format(part=part), style[part])
    if seen != set(expected):
        out.append(texts["styles_cover"])
    return out
