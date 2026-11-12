import hashlib
import json

from .....core.report.template import objects as template_objects
from .....core.report.template import scalars as template_scalars
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError
from . import design, styles


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in design.layer_elements(entry)
    ]
    data = {"design": entry.get("design"), "names": entry.get("names"), "elements": measured}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _properties(objects: dict, name: str, state: bool = False) -> dict:
    entries = objects.get(name)
    if not isinstance(entries, list):
        return {}
    selector = {"id": "default"} if state else None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("selector") == selector and isinstance(entry.get("properties"), dict):
            return entry["properties"]
    return {}


def _surface_problems(surface: dict, source: dict) -> list[str]:
    if not all(isinstance(surface.get(key), dict) for key in ("objects", "container")):
        return []
    objects, container = surface["objects"], surface["container"]
    radius = source["radius"]
    out = []
    if _properties(objects, "shape") != {"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}:
        out.append("header surface must retain its interpreted shape and radius")
    for kind, sample, color in (("fill", "background", "fillColor"), ("outline", "border", "lineColor")):
        present = source[sample] is not None
        if _properties(objects, kind).get("show") is not present:
            out.append(f"header surface must retain its interpreted {sample} visibility")
        properties = _properties(objects, kind, True)
        if present:
            fill = properties.get(color)
            if not isinstance(fill, dict) or set(fill) != {"solid"} or not template_scalars.colour(fill["solid"]):
                out.append(f"header surface {sample} needs its measured colour")
        if properties.get("transparency" if kind == "fill" else "weight") != (0 if kind == "fill" else 1):
            out.append(f"header surface {sample} must retain its compiled appearance")
    for key in ("title", "background", "border", "dropShadow", "visualHeader"):
        if _properties(container, key).get("show") is not False:
            out.append(f"header surface container {key} must be disabled")
    if _properties(container, "padding", True) != dict.fromkeys(("left", "top", "right", "bottom"), 0):
        out.append("header surface container must preserve zero padding")
    return out


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = design.validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    records = entry.get("header_visuals")
    if not chosen and not records:
        return []
    out = []
    if entry.get("header_visuals_source") != fingerprint(entry):
        out.append("header visuals are missing or stale for the current staged interpretation")
    if not isinstance(records, list):
        return [*out, "header visuals must be a list of interpreted groups"]
    expected, seen = {tuple(group["box"]): group for group in chosen}, set()
    for group in records:
        if not isinstance(group, dict) or set(group) != {"box", "surface", "items"} or design.as_box(group["box"]) not in expected:
            out.append("header visuals must name only current unnamed header boxes")
            continue
        box = tuple(group["box"])
        if box in seen:
            out.append("header visuals must name each group once")
        seen.add(box)
        surface = group["surface"]
        if not isinstance(surface, dict) or set(surface) != {"objects", "container"}:
            out.append("compiled header surface must contain objects and container")
        else:
            for key in ("objects", "container"):
                out += template_objects.object_problems(f"header.surface.{key}", surface[key])
            out += _surface_problems(surface, expected[box]["surface"])
        if not isinstance(group["items"], list):
            out.append("header visuals must retain the interpreted children")
            continue
        originals = {item["id"]: item for item in expected[box]["items"]}
        saved_ids = [item.get("id") for item in group["items"] if isinstance(item, dict)]
        if len(saved_ids) != len(originals) or any(not isinstance(identity, str) for identity in saved_ids) or set(saved_ids) != set(originals):
            out.append("header visuals must preserve every child exactly once")
        for item in group["items"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
                continue
            source = originals[item["id"]]
            keys = {"id", "kind", "box", "asset"} if source["kind"] == "image" else {"id", "kind", "box", "style", "content"}
            if set(item) != keys or any(item.get(key) != source[key] for key in ("id", "kind", "box")):
                out.append("header visuals must retain interpreted child identity, kind and geometry")
                continue
            if source["kind"] == "image":
                if item["asset"] != styles.asset_file(source["id"]):
                    out.append("header image must retain its generated source asset")
                continue
            if item["content"] != source["content"]:
                out.append("header text must retain its literal content or dynamic intent and binding")
            style = item["style"]
            if not isinstance(style, dict):
                out.append("header text style must be a mapping")
                continue
            if style.get("alignment") != source["alignment"] or any(style.get(key) != value for key, value in source["typography"].items()):
                out.append("header text must retain its interpreted typography and alignment")
            out += template_text_runs.text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
    if seen != set(expected):
        out.append("header visuals must cover exactly the current unnamed header elements")
    return out
