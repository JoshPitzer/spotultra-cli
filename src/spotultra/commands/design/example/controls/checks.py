import hashlib
import json

from .....core.report import controls
from .....core.report.template import objects as template_objects
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError
from . import design


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in design.layer_elements(entry)
    ]
    return hashlib.sha256(json.dumps({"design": entry.get("design"), "elements": measured}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = design.validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("control_visuals_source") != fingerprint(entry):
        out.append("control visuals are missing or stale for the current staged interpretation")
    records = entry.get("control_visuals")
    if not isinstance(records, list):
        return [*out, "control visuals must be a list of outer boxes and interpreted child visuals"]
    expected = {tuple(group["box"]): group for group in chosen}
    seen = set()
    for group in records:
        if not isinstance(group, dict) or set(group) != {"box", "items"} or design.as_box(group["box"]) not in expected:
            out.append("control visuals must name only current outer control boxes")
            continue
        box = tuple(group["box"])
        if box in seen:
            out.append("control visuals must name each outer control once")
        seen.add(box)
        out += controls.definition_problems({"items": group["items"]}, box)
        if not isinstance(group["items"], list):
            continue
        originals = {item["id"]: item for item in expected[box]["items"]}
        saved_ids = [item["id"] for item in group["items"] if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if len(saved_ids) != len(originals) or set(saved_ids) != set(originals):
            out.append("control visuals must preserve every interpreted child exactly once")
        for item in group["items"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
                continue
            source = originals[item["id"]]
            action = source["action"] or {"intent": None, "binding": None}
            expected_meta = {
                **{key: source[key] for key in ("id", "kind", "box", "state")},
                "label": source["label"]["text"] if source["label"] else None,
                "intent": action["intent"],
                "binding": action["binding"],
            }
            if any(item.get(key) != value for key, value in expected_meta.items()):
                out.append("control visuals must retain their interpreted child identity, content, state and action")
            for part in ("objects", "container"):
                out += template_objects.object_problems(f"control.{part}", item.get(part))
            if item.get("label") is not None:
                style = item.get("label_style")
                if isinstance(style, dict):
                    if style.get("alignment") not in ("left", "center", "right"):
                        out.append("control label alignment must be left, center or right")
                    style = {key: value for key, value in style.items() if key != "alignment"}
                out += template_text_runs.text_run_problems(style, require_typography=True)
    if seen != set(expected):
        out.append("control visuals must cover exactly the current outer controls")
    return out
