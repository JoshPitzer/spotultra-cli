from .....core.report import slots
from .....core.report.layout import bounds
from .....core.report.template import objects as template_objects
from .....errors import ProjectError
from ..measurements import fingerprint
from . import design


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
        if not isinstance(item, dict) or set(item) != {styled["box"], styled["style"]} or bounds(item[styled["box"]]) not in expected:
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
