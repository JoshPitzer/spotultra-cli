import hashlib
import json

from .....core.report import figure_components
from .....core.report.template import objects as template_objects
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError
from . import design, samples


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in samples.layer_elements(entry)
    ]
    source = {"design": entry.get("design"), "elements": measured}
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = design.validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("figure_styles_source") != fingerprint(entry):
        out.append("figure styles are missing or stale for the current staged design")
    records = entry.get("figure_styles")
    if not isinstance(records, list):
        return [*out, "figure styles must be a list of measured card boxes and compiled styles"]
    expected = {tuple(item["box"]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {"box", "style"} or figure_components.box(item["box"]) not in expected:
            out.append("figure styles must name only current measured card boxes")
            continue
        box = tuple(item["box"])
        if box in seen:
            out.append("figure styles must name each card once")
        seen.add(box)
        style = item["style"]
        components = expected[box].get("components", [])
        extras = {"components", "value_box", "label_box"} if components else set()
        if not isinstance(style, dict) or set(style) != {"objects", "container", "label_text", *extras}:
            out.append("each compiled figure style must contain objects, container and label_text")
            continue
        component_problems = figure_components.problems(style, box)
        out.extend(component_problems)
        if components and not component_problems:
            names = ("id", "role", "box")
            planned = [[child[k] for k in names] for child in components]
            compiled = [[child[k] for k in names] for child in style["components"]]
            label = expected[box]["label"]
            if compiled != planned or style["value_box"] != expected[box]["value"]["box"] or style["label_box"] != (label and label["box"]):
                out.append("compiled figure components must preserve the reviewed roles and geometry")
        for part in ("objects", "container"):
            out += template_objects.object_problems(f"figure.{part}", style[part])
        label = style["label_text"]
        if not isinstance(label, dict) or set(label) != {"transform", "character_spacing"}:
            out.append("compiled figure label_text must contain transform and character_spacing")
        else:
            out += template_text_runs.text_run_problems(label)
    if seen != set(expected):
        out.append("figure styles must cover exactly the current figure cards")
    return out
