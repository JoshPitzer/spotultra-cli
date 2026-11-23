import hashlib
import json

from .....core.report import figure_components, slots
from .....core.report.template import objects as template_objects
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError
from . import design, samples


def fingerprint(entry: dict) -> str:
    keys = design.records()
    element = keys["element"]
    looked = (element["box"], element["fill"], element["around"], element["outline"], element["ink"])
    measured = [
        {
            **{key: item[key] for key in looked if key in item},
            "parts": [{key: part[key] for key in looked if key in part} for part in item.get(element["parts"], [])],
        }
        for item in samples.layer_elements(entry)
    ]
    source = {"design": entry.get(keys["target"]["design"]), "elements": measured}
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict) -> list[str]:
    keys, texts = design.records(), design.messages()
    target, styled, choice = keys["target"], keys["style_record"], keys["figure_design"]
    role_box, child_keys = keys["figure_role"]["box"], keys["figure_component"]
    if entry.get(target["status"]) != keys["statuses"]["captured"]:
        return []
    try:
        chosen = design.validate(entry, entry.get(target["design"]))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get(target["figure_styles_source"]) != fingerprint(entry):
        out.append(texts["styles_stale"])
    records = entry.get(target["figure_styles"])
    if not isinstance(records, list):
        return [*out, texts["styles_list"]]
    expected = {tuple(item[choice["box"]]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {styled["box"], styled["style"]} or figure_components.box(item[styled["box"]]) not in expected:
            out.append(texts["styles_box"])
            continue
        box = tuple(item[styled["box"]])
        if box in seen:
            out.append(texts["styles_once"])
        seen.add(box)
        style = item[styled["style"]]
        components = expected[box].get(choice["components"], [])
        extras = {"components", "value_box", "label_box"} if components else set()
        if not isinstance(style, dict) or set(style) != {*slots.FIGURE_KEYS, *extras}:
            out.append(texts["styles_keys"])
            continue
        component_problems = figure_components.problems(style, box)
        out.extend(component_problems)
        if components and not component_problems:
            names = ("id", "role", "box")
            planned = [[child[child_keys[k]] for k in names] for child in components]
            compiled = [[child[k] for k in names] for child in style["components"]]
            label = expected[box][choice["label"]]
            if compiled != planned or style["value_box"] != expected[box][choice["value"]][role_box] or style["label_box"] != (label and label[role_box]):
                out.append(texts["styles_components"])
        for part in ("objects", "container"):
            out += template_objects.object_problems(texts["styles_part"].format(part=part), style[part])
        label = style["label_text"]
        if not isinstance(label, dict) or set(label) != {"transform", "character_spacing"}:
            out.append(texts["label_text_keys"])
        else:
            out += template_text_runs.text_run_problems(label)
    if seen != set(expected):
        out.append(texts["styles_cover"])
    return out
