import hashlib
import json
import math
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

from .... import config, datafiles
from ....core import storage
from ....core.catalog import content as catalog_content
from ....core.catalog import roots as catalog_roots
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from ....exchange import instructions, layout
from . import comparison_context, comparison_evidence


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["preview_compare"]


def _comparison() -> dict:
    return layout.names()["template_comparison"]


def _within(inner, outer):
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _canvas_box(screenshot, size, supplied):
    width, height = size
    box = framing_boxes.parse_box(supplied, screenshot.size) if supplied else (0, 0, *screenshot.size)
    span_x, span_y = box[2] - box[0], box[3] - box[1]
    if abs(span_x * height - span_y * width) > max(width, height):
        raise ProjectError(_messages()["canvas_box"].format(span_x=span_x, span_y=span_y, width=width, height=height))
    return box


def _crop_bounds(component, size, margin):
    comparison = _comparison()
    keys, native_box = comparison["component"], comparison["native"]["box"]
    boxes = [component[keys["box"]], component.get(keys["source_box"]) or component[keys["box"]], *(item[native_box] for item in component[keys["emitted"]])]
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
            records = config.data(*datafiles.EXAMPLE_RECORDS)
            states = records["navigation_states"]
            if path and (path[-1] in (records["design_node"]["box"], states["normal"], states["selected"]) or records["design_choice"]["palette"] in path):
                yield records["warning_ids"]["path_separator"].join(map(str, path)), design
        else:
            for i, child in enumerate(design):
                yield from _reviewed_boxes(child, (*path, i))


def _annotations(component):
    comparison = _comparison()
    keys, native_box, notes = comparison["component"], comparison["native"]["box"], comparison["annotations"]
    part_box, name = config.data(*datafiles.EXAMPLE_RECORDS)["element"]["box"], layout.names()["result"]["name"]
    outer = component[keys["box"]]
    reviewed = {path: box for path, box in _reviewed_boxes(component.get(keys["design"]) or {}) if box != outer}
    element = component.get(keys["source_box"])
    if element and element != outer:
        reviewed[notes["source_element"]] = element
    parts = []
    for item in component.get(keys["parts"]) or []:
        box = item[part_box]
        if not any(_within(box, chosen) for chosen in reviewed.values()):
            parts.append(box)
    distinct = {item[name]: item[native_box] for item in component[keys["emitted"]] if item[native_box] != outer and item[native_box] not in reviewed.values()}
    return {notes["slot"]: outer, notes["reviewed"]: reviewed, notes["other_measured_parts"]: parts, notes["other_native_bounds"]: distinct}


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
        draw.text((x + gap, guide["caption_top"]), label, fill=guide["caption_color"])
        out.paste(panel.resize(cell, Image.Resampling.LANCZOS) if cell != panel.size else panel, (x, text_height))
    return out


def _screenshot_info(shown, path, shot, frame, context, own, result, guide):
    screenshot_info = {
        shown["file"]: str(path.resolve()),
        shown["pixels_sha256"]: hashlib.sha256(shot.tobytes()).hexdigest(),
        shown["size"]: list(shot.size),
        shown["canvas_box"]: list(frame),
        shown["page"]: context[own["page"]],
        result["association"]: guide["association"],
    }
    return screenshot_info


def _overview(canvas, selected, keys, guide, identity_key, width):
    overview = canvas.copy()
    draw = ImageDraw.Draw(overview)
    for component in selected:
        x, y, _, _ = component[keys["box"]]
        _draw_boxes(overview, [component[keys["box"]]], guide["colours"]["slot"], width)
        draw.text(
            (x + guide["label_offset"], y + 1), component[identity_key], fill=guide["colours"]["slot"], stroke_width=1, stroke_fill=guide["caption_color"]
        )
    return overview


def _output_dir(context, screenshot_info, selected, guide, root, names, files, result, messages):
    fingerprint = hashlib.sha256(json.dumps([context, screenshot_info, selected], sort_keys=True).encode()).hexdigest()[: guide["fingerprint_chars"]]
    comparisons = catalog_content.preview_dir(root).resolve() / names["template_preview"]["work_folder"] / files["folder"]
    output = comparisons / context[result["report_template"]] / fingerprint
    if not output.resolve().is_relative_to(root.resolve()) or output.resolve() != output:
        raise ProjectError(messages["output_outside"])
    return output


def _compare_components(selected, identity_key, canvas, guide, messages, frame, shot, notes, width, files, keys, staging, output, context, names, detail):
    for item in selected:
        identity = item[identity_key]
        bounds = _crop_bounds(item, canvas.size, guide["context_pixels"])
        mapped = comparison_evidence.map_box(bounds, canvas.size, frame)
        if mapped[2] <= mapped[0] or mapped[3] <= mapped[1]:
            raise ProjectError(messages["too_small"].format(component=identity))
        annotation = _annotations(item)
        annotated = canvas.copy()
        _draw_boxes(annotated, annotation[notes["other_measured_parts"]], guide["colours"]["measured"])
        _draw_boxes(annotated, annotation[notes["reviewed"]].values(), guide["colours"]["reviewed"], width)
        _draw_boxes(annotated, annotation[notes["other_native_bounds"]].values(), guide["colours"]["native"])
        _draw_boxes(annotated, [annotation[notes["slot"]]], guide["colours"]["slot"], width)
        original = canvas.crop(bounds)
        displayed = shot.crop(mapped).resize(original.size, Image.Resampling.LANCZOS)
        filename = files["sheet"].format(component=identity.replace(":", files["sheet_separator"]))
        labels = [guide["component_caption"].format(component=identity, label=label) for label in guide["component_labels"]]
        _sheet((original, annotated.crop(bounds), displayed), labels, guide).save(storage.child_path(staging, filename))
        detail.append(
            {
                **item,
                keys["annotations"]: annotation,
                keys["observations"]: comparison_evidence.inspect(item, canvas, shot, frame),
                keys["unrepresented"]: item[keys["slot"]].get("visual", {}).get("unrepresented", []),
                keys["source_crop"]: list(bounds),
                keys["screenshot_crop"]: list(mapped),
                keys["image"]: str(output / filename),
                keys["inspect"]: guide["inspect"][item[keys["role"]]],
                keys["correction"]: guide["corrections"][item[keys["role"]]].format(
                    example=context[names["template_result"]["example"]], layer=item[keys["layer"]]
                ),
            }
        )


def _write_evidence(context, own, screenshot_info, guide, detail, output, files, result, staging):
    evidence = {
        **context,
        own["screenshot"]: screenshot_info,
        own["legend"]: guide["legend"],
        own["components"]: detail,
        own["overview"]: str(output / files["overview"]),
        result["next"]: guide["next"],
    }
    storage.atomic_json(staging / files["evidence"], evidence)
    return evidence


def _comparison_result(comparison, identity_key, keys, context, own, screenshot_info, evidence, result, output, files, detail, guide):
    observed, statuses = comparison["observation"], comparison["statuses"]
    shown_keys = (identity_key, keys["mapping"], keys["image"], keys["inspect"], keys["correction"])
    flagged = (statuses["different"], statuses["inspect"])
    return {
        **context,
        own["screenshot"]: screenshot_info,
        own["overview"]: evidence[own["overview"]],
        result["evidence"]: str(output / files["evidence"]),
        own["components"]: [
            {
                **{key: item[key] for key in shown_keys},
                **({keys["unrepresented"]: item[keys["unrepresented"]]} if item[keys["unrepresented"]] else {}),
                keys["findings"]: [
                    value[observed["finding"]]
                    for value in item[keys["observations"]].values()
                    if value.get(observed["status"]) in flagged and value.get(observed["finding"])
                ],
            }
            for item in detail
        ],
        result["next"]: guide["next"],
    }


def run(reference: str | None, screenshot: str | None, source: str | None, canvas_box: str | None, page: str | None, slot: str | None):
    messages = _messages()
    if not reference:
        raise ProjectError(messages["no_template"])
    root = catalog_roots.catalog_root().resolve()
    guide = yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_COMPARISON)).read_text())
    if not screenshot:
        raise ProjectError(guide["screenshot_required"])
    path = Path(screenshot).expanduser()
    if not path.is_file():
        raise ProjectError(instructions.text("screenshot_missing", path=path))
    names = layout.names()
    comparison, result = names["template_comparison"], names["result"]
    files, own, keys, notes, shown = comparison["files"], comparison["record"], comparison["component"], comparison["annotations"], comparison["screenshot"]
    identity_key, width = result["id"], guide["emphasis_width"]
    context = comparison_context.load(root, reference, source, page)
    canvas = context.pop("source_canvas")
    components = context.pop(own["components"])
    if not components:
        raise ProjectError(messages["no_components"])
    selected = [item for item in components if slot is None or slot in (item[identity_key], item[keys["role"]])]
    if not selected:
        raise ProjectError(messages["no_component"].format(slot=slot, components=config.listed(item[identity_key] for item in components)))
    shot = framing_loading.load(path)
    frame = _canvas_box(shot, canvas.size, canvas_box)
    screenshot_info = _screenshot_info(shown, path, shot, frame, context, own, result, guide)
    overview = _overview(canvas, selected, keys, guide, identity_key, width)
    output = _output_dir(context, screenshot_info, selected, guide, root, names, files, result, messages)
    detail = []
    with storage.staged_directory(output) as staging:
        page_panels = (canvas, overview, shot.crop(frame).resize(canvas.size, Image.Resampling.LANCZOS))
        _sheet(page_panels, guide["page_labels"], guide, guide["page_panel_width"]).save(staging / files["overview"])
        _compare_components(selected, identity_key, canvas, guide, messages, frame, shot, notes, width, files, keys, staging, output, context, names, detail)
        evidence = _write_evidence(context, own, screenshot_info, guide, detail, output, files, result, staging)
    return _comparison_result(comparison, identity_key, keys, context, own, screenshot_info, evidence, result, output, files, detail, guide)
