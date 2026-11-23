import hashlib
import json

from .....core.report import controls, pbir
from .....core.report.template import objects as template_objects
from .....core.report.template import text_runs as template_text_runs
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


def problems(entry: dict) -> list[str]:
    keys, texts = design.records(), design.messages()
    target, styled, group_keys = keys["target"], keys["style_record"], keys["control_design"]
    item_keys, label_keys, action_keys = keys["control_item"], keys["control_label"], keys["control_action"]
    if entry.get(target["status"]) != keys["statuses"]["captured"]:
        return []
    try:
        chosen = design.validate(entry, entry.get(target["design"]))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get(target["control_visuals_source"]) != fingerprint(entry):
        out.append(texts["visuals_stale"])
    records = entry.get(target["control_visuals"])
    if not isinstance(records, list):
        return [*out, texts["visuals_list"]]
    expected = {tuple(group[group_keys["box"]]): group for group in chosen}
    seen = set()
    for group in records:
        if not isinstance(group, dict) or set(group) != {styled["box"], styled["items"]} or design.as_box(group[styled["box"]]) not in expected:
            out.append(texts["visuals_box"])
            continue
        box = tuple(group[styled["box"]])
        if box in seen:
            out.append(texts["visuals_once"])
        seen.add(box)
        out += controls.definition_problems({"items": group[styled["items"]]}, box)
        if not isinstance(group[styled["items"]], list):
            continue
        originals = {item[item_keys["id"]]: item for item in expected[box][group_keys["items"]]}
        saved_ids = [item["id"] for item in group[styled["items"]] if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if len(saved_ids) != len(originals) or set(saved_ids) != set(originals):
            out.append(texts["visuals_children"])
        for item in group[styled["items"]]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
                continue
            source = originals[item["id"]]
            action = source[item_keys["action"]] or {action_keys["intent"]: None, action_keys["binding"]: None}
            expected_meta = {
                **{key: source[item_keys[key]] for key in ("id", "kind", "box", "state")},
                "label": source[item_keys["label"]][label_keys["text"]] if source[item_keys["label"]] else None,
                "intent": action[action_keys["intent"]],
                "binding": action[action_keys["binding"]],
            }
            if any(item.get(key) != value for key, value in expected_meta.items()):
                out.append(texts["visuals_child"])
            for part in ("objects", "container"):
                out += template_objects.object_problems(texts["visuals_part"].format(part=part), item.get(part))
            if item.get("label") is not None:
                style = item.get("label_style")
                if isinstance(style, dict):
                    if style.get("alignment") not in pbir.names()["alignment_values"].values():
                        out.append(texts["visuals_alignment"])
                    style = {key: value for key, value in style.items() if key != "alignment"}
                out += template_text_runs.text_run_problems(style, require_typography=True)
    if seen != set(expected):
        out.append(texts["visuals_cover"])
    return out
