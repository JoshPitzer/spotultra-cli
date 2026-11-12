import hashlib
import json

from .....core.report import slots
from .....core.report.template import objects as template_objects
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


def problems(entry: dict, modes: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = design.validate(entry, entry.get("design"), modes)
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("slicer_styles_source") != fingerprint(entry):
        out.append("slicer styles are missing or stale for the current staged design")
    records = entry.get("slicer_styles")
    if not isinstance(records, list):
        return [*out, "slicer styles must be a list of measured boxes and compiled styles"]
    expected = {tuple(item["box"]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {"box", "style"} or design.as_box(item["box"]) not in expected:
            out.append("slicer styles must name only current measured boxes")
            continue
        box = tuple(item["box"])
        if box in seen:
            out.append("slicer styles must name each element once")
        seen.add(box)
        style = item["style"]
        if not isinstance(style, dict) or not {"objects", "container"} <= set(style) or set(style) - set(slots.SLICER_KEYS):
            out.append(
                "each compiled slicer style contains objects, container, its interpreted mode and field_type, and a label when the header sits beside the input"
            )
            continue
        if any(style.get(key) != expected[box][key] for key in ("mode", "field_type")):
            out.append("slicer styles must preserve the interpreted mode and field_type")
        for part in ("objects", "container"):
            out += template_objects.object_problems(f"slicer.{part}", style[part])
    if seen != set(expected):
        out.append("slicer styles must cover exactly the current elements")
    return out
