import hashlib
import json
import math
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

from .... import config
from ....core import storage
from ....core.catalog import content as catalog_content
from ....core.catalog import roots as catalog_roots
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from ....service import auth, capture, powerbi
from . import comparison_context, comparison_evidence


def _within(inner, outer):
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _canvas_box(screenshot, size, supplied):
    width, height = size
    box = framing_boxes.parse_box(supplied, screenshot.size) if supplied else (0, 0, *screenshot.size)
    span_x, span_y = box[2] - box[0], box[3] - box[1]
    if abs(span_x * height - span_y * width) > max(width, height):
        raise ProjectError(
            f"rendered area is {span_x} × {span_y}; the report canvas is {width} × {height}. "
            "Capture the entire page at fit-to-page or pass --canvas-box L,T,R,B in screenshot pixels, excluding toolbars, margins and panes"
        )
    return box


def _crop_bounds(component, size, margin):
    boxes = [component["box"], component.get("source_box") or component["box"], *(item["box"] for item in component["emitted"])]
    return (
        max(0, min(box[0] for box in boxes) - margin),
        max(0, min(box[1] for box in boxes) - margin),
        min(size[0], max(box[2] for box in boxes) + margin),
        min(size[1], max(box[3] for box in boxes) + margin),
    )


def _reviewed_boxes(design, path=()):
    if isinstance(design, dict):
        for key, child in design.items():
            yield from _reviewed_boxes(child, (*path, key))
    elif isinstance(design, list):
        if len(design) == 4 and all(type(v) is int for v in design):
            if path and (path[-1] in ("box", "normal", "selected") or "palette" in path):
                yield ".".join(map(str, path)), design
        else:
            for i, child in enumerate(design):
                yield from _reviewed_boxes(child, (*path, i))


def _annotations(component):
    outer = component["box"]
    reviewed = {path: box for path, box in _reviewed_boxes(component.get("design") or {}) if box != outer}
    element = component.get("source_box")
    if element and element != outer:
        reviewed["source element"] = element
    parts = []
    for item in component.get("parts") or []:
        box = item["box"]
        if not any(_within(box, chosen) for chosen in reviewed.values()):
            parts.append(box)
    distinct = {item["name"]: item["box"] for item in component["emitted"] if item["box"] != outer and item["box"] not in reviewed.values()}
    return {"slot": outer, "reviewed": reviewed, "other_measured_parts": parts, "other_native_bounds": distinct}


def _draw_boxes(image, boxes, colour, width=1):
    draw = ImageDraw.Draw(image)
    for left, top, right, bottom in boxes:
        draw.rectangle((left, top, right - 1, bottom - 1), outline=colour, width=width)


def _sheet(panels, labels, guide, maximum=None):
    w, h = panels[0].size
    scale = min(1, maximum / w) if maximum else 1
    cell = max(1, round(w * scale)), max(1, round(h * scale))
    text_height, gap = guide["caption_height"], guide["column_gap"]
    caption_width = math.ceil(max(ImageDraw.Draw(panels[0]).textlength(label) for label in labels)) + gap * 2
    column = max(caption_width, cell[0])
    out = Image.new("RGB", (column * len(panels) + gap * (len(panels) - 1), cell[1] + text_height), guide["sheet_background"])
    draw = ImageDraw.Draw(out)
    for index, (panel, label) in enumerate(zip(panels, labels, strict=True)):
        x = index * (column + gap)
        draw.text((x + gap, 3), label, fill=guide["caption_color"])
        out.paste(panel.resize(cell, Image.Resampling.LANCZOS) if cell != panel.size else panel, (x, text_height))
    return out


def _capture(root, context, size, guide):
    known = context["provenance"]
    if not known.get("report_id") or not known.get("workspace_id"):
        raise ProjectError(guide["capture"]["undeployed"])
    recorded = catalog_roots.read(root).get("os")
    if not capture.available(recorded):
        link = powerbi.report_url(known["workspace_id"], known["report_id"])
        raise ProjectError(guide["capture"]["unavailable"].format(os=recorded or "not recorded in scaffold.json", url=link))
    out = catalog_content.preview_dir(root).resolve() / ".spotultra" / "captures" / context["report_template"] / f"{context['page_id']}.png"
    if not out.is_relative_to(root.resolve()):
        raise ProjectError("capture output must stay inside the catalog without symbolic links")
    out.parent.mkdir(parents=True, exist_ok=True)
    address = powerbi.report(known["workspace_id"], known["report_id"]).get("embedUrl")
    if not address:
        raise ProjectError(guide["capture"]["undeployed"])
    taken = capture.page(recorded, auth.token(auth.resource("powerbi")), address, known["report_id"], context["page_id"], size, out)
    with Image.open(out) as image:
        fitted = image.convert("RGB").resize(size, Image.Resampling.LANCZOS) if image.size != tuple(size) else image.convert("RGB")
    fitted.save(out)
    return {key: taken[key] for key in ("file", "seconds", "blocked", "errors")}


def run(reference: str | None, screenshot: str | None, source: str | None, canvas_box: str | None, page: str | None, slot: str | None):
    if not reference:
        raise ProjectError("report-template compare needs a template")
    root = catalog_roots.resolve(None, Path.cwd()).resolve()
    path = Path(screenshot).expanduser() if screenshot else None
    if path is not None and not path.is_file():
        raise ProjectError(f"rendered screenshot does not exist: {path}")
    if path is None and canvas_box:
        raise ProjectError("--canvas-box describes a supplied --screenshot; a page SpotUltra captures is already the canvas")
    guide = yaml.safe_load((config.data_root() / "example" / "comparison.yaml").read_text())
    context = comparison_context.load(root, reference, source, page)
    canvas = context.pop("source_canvas")
    components = context.pop("components")
    if not components:
        raise ProjectError("the selected template has no reviewed components to compare")
    selected = [item for item in components if slot is None or slot in (item["id"], item["role"])]
    if not selected:
        raise ProjectError(f"no component matched --slot {slot!r}; choose one of {', '.join(item['id'] for item in components)}")
    captured = None
    if path is None:
        captured = _capture(root, context, canvas.size, guide)
        path = Path(captured["file"])
    shot = framing_loading.load(path)
    frame = _canvas_box(shot, canvas.size, canvas_box)
    screenshot_info = {
        "file": str(path.resolve()),
        "pixels_sha256": hashlib.sha256(shot.tobytes()).hexdigest(),
        "size": list(shot.size),
        "canvas_box": list(frame),
        "page": context["page"],
        "association": guide["capture"]["captured" if captured else "supplied"],
        **({"capture": {key: captured[key] for key in ("seconds", "blocked", "errors")}} if captured else {}),
    }
    overview = canvas.copy()
    draw = ImageDraw.Draw(overview)
    for component in selected:
        x, y, _, _ = component["box"]
        _draw_boxes(overview, [component["box"]], guide["colours"]["slot"], 2)
        draw.text((x + 2, y + 1), component["id"], fill=guide["colours"]["slot"], stroke_width=1, stroke_fill=guide["caption_color"])
    fingerprint = hashlib.sha256(json.dumps([context, screenshot_info, selected], sort_keys=True).encode()).hexdigest()[:20]
    output = catalog_content.preview_dir(root).resolve() / ".spotultra" / "comparisons" / context["report_template"] / fingerprint
    if not output.resolve().is_relative_to(root.resolve()) or output.resolve() != output:
        raise ProjectError("comparison output must stay inside the catalog without symbolic links")
    detail = []
    with storage.staged_directory(output) as staging:
        page_panels = (canvas, overview, shot.crop(frame).resize(canvas.size, Image.Resampling.LANCZOS))
        _sheet(page_panels, guide["page_labels"], guide, guide["page_panel_width"]).save(staging / "page.png")
        for item in selected:
            bounds = _crop_bounds(item, canvas.size, guide["context_pixels"])
            mapped = comparison_evidence.map_box(bounds, canvas.size, frame)
            if mapped[2] <= mapped[0] or mapped[3] <= mapped[1]:
                raise ProjectError(f"rendered screenshot is too small for component {item['id']}; capture the complete page at a larger scale")
            annotation = _annotations(item)
            annotated = canvas.copy()
            _draw_boxes(annotated, annotation["other_measured_parts"], guide["colours"]["measured"])
            _draw_boxes(annotated, annotation["reviewed"].values(), guide["colours"]["reviewed"], 2)
            _draw_boxes(annotated, annotation["other_native_bounds"].values(), guide["colours"]["native"])
            _draw_boxes(annotated, [annotation["slot"]], guide["colours"]["slot"], 2)
            original = canvas.crop(bounds)
            displayed = shot.crop(mapped).resize(original.size, Image.Resampling.LANCZOS)
            filename = item["id"].replace(":", "-") + ".png"
            labels = [f"{item['id']}   {label}" for label in guide["component_labels"]]
            _sheet((original, annotated.crop(bounds), displayed), labels, guide).save(storage.child_path(staging, filename))
            detail.append(
                {
                    **item,
                    "annotations": annotation,
                    "observations": comparison_evidence.inspect(item, canvas, shot, frame),
                    "unrepresented": item["slot"].get("visual", {}).get("unrepresented", []),
                    "source_crop": list(bounds),
                    "screenshot_crop": list(mapped),
                    "image": str(output / filename),
                    "inspect": guide["inspect"][item["role"]],
                    "correction": guide["corrections"][item["role"]].format(example=context["example"], layer=item["layer"]),
                }
            )
        evidence = {
            **context,
            "screenshot": screenshot_info,
            "legend": guide["legend"],
            "components": detail,
            "overview": str(output / "page.png"),
            "next": guide["next"],
        }
        storage.atomic_json(staging / "evidence.json", evidence)
    return {
        **context,
        "screenshot": screenshot_info,
        "overview": evidence["overview"],
        "evidence": str(output / "evidence.json"),
        "components": [
            {
                **{key: item[key] for key in ("id", "mapping", "image", "inspect", "correction")},
                **({"unrepresented": item["unrepresented"]} if item["unrepresented"] else {}),
                "findings": [
                    value["finding"] for value in item["observations"].values() if value.get("status") in ("different", "inspect") and value.get("finding")
                ],
            }
            for item in detail
        ],
        "next": guide["next"],
    }
