import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image

from .... import config, datafiles
from ....core.design import constants, measure, rendering, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import canvas as framing_canvas
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from . import cutouts, readiness, staging, transaction, warning
from .figures import design as figure_design

FIGURES_TARGET = constants.FIGURES_TARGET


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["ruler"]


def _short(layer: str, specs: dict) -> str:
    spec = specs.get(layer)
    return spec["layer"] if spec is not None and spec["step"] == constants.records()["actions"]["layers"] else layer


def run(
    raw: Path, stage: Path, box: str | None, crop: bool, raw_image: bool, row: int | None, column: int | None, layer: str | None, profile: str | None
) -> dict:
    records, messages = constants.records(), _messages()
    result, keys = records["result"], records["target"]
    if layer:
        if (
            box is not None
            or (crop and _short(layer, staging.targets()) != staging.targets()[FIGURES_TARGET]["layer"])
            or raw_image
            or row is not None
            or column is not None
            or profile
        ):
            raise ProjectError(messages["layer_omit"])
        return _layer(stage, layer, crop)
    if profile and (not box or row is not None or column is not None):
        raise ProjectError(messages["profile"])
    on_raw, image, back, out = _opened(raw, stage, raw_image, records, result, keys)
    if row is not None and column is not None:
        raise ProjectError(messages["row_or_column"])
    if row is not None or column is not None:
        bounds = framing_boxes.parse_box(box, image.size) if box else (0, 0, *image.size)
        out[result["line"]] = measure.line(image, row, column, bounds)
        if crop:
            out.update(_crop(image, stage, bounds, on_raw))
        return out
    if box:
        chosen = framing_boxes.parse_box(box, image.size)
        out[result["region"]] = measure.region(image, back, chosen, compare_background=True, profile_axis=profile)
        if crop:
            out.update(_crop(image, stage, chosen, on_raw))
        return out
    _overview(image, back, stage, on_raw, out, records, result, keys, messages)
    if crop:
        out.update(_crop(image, stage, (0, 0, *image.size), on_raw))
    return out


def _opened(raw: Path, stage: Path, raw_image: bool, records: dict, result: dict, keys: dict) -> tuple:
    canvas_path = stage / constants.CANVAS_FILE
    on_raw = raw_image or not canvas_path.is_file()
    if not on_raw:
        transaction.require(stage)
    image = framing_loading.load(raw if on_raw else canvas_path)
    back_path = stage / constants.BACKGROUND_FILE
    back = framing_loading.load(back_path) if not on_raw and back_path.is_file() else None
    out: dict = {result["image"]: records["measured_images"]["raw"] if on_raw else constants.CANVAS_FILE, result["size"]: list(image.size)}
    if on_raw and image.info.get(keys["input_normalization"]):
        out[result["input_normalization"]] = image.info[keys["input_normalization"]]
    return on_raw, image, back, out


def _overview(image, back, stage: Path, on_raw: bool, out: dict, records: dict, result: dict, keys: dict, messages: dict) -> None:
    if on_raw:
        candidate: dict = {}
        chosen_box, colour = framing_canvas.canvas_choice(image, candidate)
        out[result["frame"]] = measure.frame(image, chosen_box, candidate)
        out[result["canvas_box"]] = list(chosen_box)
        out[result["dominant_colour"]] = shades.hex_colour(colour)
    else:
        record = staging.manifest(stage)
        finding = record[records["stage"]["targets"]][constants.BACKGROUND_TARGET]
        if back is not None:
            out[result["canvas_colour"]] = finding.get(keys["colour"])
            shown = (keys["kind"], keys["colour"], keys["bands"], keys["varies_across"], keys["side_surfaces"], keys["coverage"], keys["chosen"])
            out[result["background"]] = {key: finding[key] for key in shown if key in finding}
            out.update(warning.projection(record))
        else:
            out[result["dominant_colour"]] = shades.hex_colour(shades.canvas_colour(image, (0, 0, *image.size)))
            out[result["note"]] = messages["no_background"]


def _layer(stage: Path, layer: str, crop: bool = False) -> dict:
    records, messages = constants.records(), _messages()
    result, keys = records["result"], records["target"]
    specs = staging.targets()
    by_layer = {spec["layer"]: name for name, spec in specs.items() if spec["step"] == records["actions"]["layers"]}
    name = _short(layer, specs)
    if name not in by_layer:
        raise ProjectError(messages["unknown_layer"].format(layer=layer, layers=config.listed(by_layer)))
    transaction.require(stage, semantic=True)
    canvas = transaction.canvas_image(stage)
    record = staging.manifest(stage)
    cutouts.derived_excludes(record, specs)
    target = by_layer[name]
    entry = record[records["stage"]["targets"]][target]
    if entry[keys["status"]] != staging.CAPTURED:
        raise ProjectError(messages["not_captured"].format(target=target, status=entry[keys["status"]]))
    path = stage / specs[target]["file"]
    regions = [tuple(box) for box in entry[keys["regions"]]]
    excludes = [tuple(box) for box in cutouts.visible_excludes(entry)]
    try:
        data = path.read_bytes()
        with Image.open(BytesIO(data)) as image:
            image.load()
            inspection = rendering.inspect_layer(canvas, image, regions, excludes)
    except (OSError, ValueError) as error:
        raise ProjectError(messages["inspect_failed"].format(path=path, error=error)) from None
    figure_parts = {}
    if name == specs[FIGURES_TARGET]["layer"]:
        coverage = figure_design.coverage(entry)
        figure_parts[result["coverage"]] = coverage
        if crop:
            overlay = stage / staging.LOOK_DIR / records["look_files"]["figure_parts"]
            staging.publish_png(rendering.figure_parts(canvas, coverage), overlay, messages["figure_parts"])
            figure_parts[result["parts_overlay"]] = str(overlay)
    return _layer_payload(stage, record, specs, entry, target, path, data, regions, excludes, inspection, figure_parts, records, result, keys)


def _layer_payload(stage, record, specs, entry, target, path, data, regions, excludes, inspection, figure_parts, records, result, keys) -> dict:
    generation = transaction.pending(stage)
    return {
        **figure_parts,
        result["target"]: target,
        result["file"]: str(path),
        result["sha256"]: hashlib.sha256(data).hexdigest(),
        result["regions"]: [list(box) for box in regions],
        result["excludes"]: [list(box) for box in excludes],
        result["elements"]: entry.get(keys["elements"], []),
        result["names"]: entry.get(keys["names"], {}),
        result["typography"]: entry.get(keys["typography"], {}),
        result["design"]: entry.get(keys["design"]),
        result["design_samples"]: entry.get(keys["design_samples"], []),
        **({result["navigation_files"]: entry[keys["navigation_files"]]} if entry.get(keys["navigation_files"]) else {}),
        **({result["navigation_bounds"]: entry[keys["navigation_bounds"]]} if entry.get(keys["navigation_bounds"]) else {}),
        result["figure_styles"]: entry.get(keys["figure_styles"], []),
        result["slicer_styles"]: entry.get(keys["slicer_styles"], []),
        result["visual_styles"]: entry.get(keys["visual_styles"], []),
        result["control_visuals"]: entry.get(keys["control_visuals"], []),
        result["header_visuals"]: entry.get(keys["header_visuals"], []),
        result["header_assets"]: entry.get(keys["header_assets"], {}),
        result["palette"]: entry.get(keys["palette"]),
        result["text_layout"]: record.get(records["stage"]["text_layout"]),
        result["text_layout_problems"]: readiness.text_layout_problems(stage, record, specs),
        result["inspection"]: inspection,
        **({result["generation_incomplete"]: generation} if generation else {}),
    }


def _crop(image, stage: Path, bounds, on_raw: bool) -> dict:
    records = constants.records()
    files, images, result = records["look_files"], records["measured_images"], records["result"]
    name = files["crop"].format(image=images["raw"] if on_raw else images["canvas"], bounds=files["crop_separator"].join(str(value) for value in bounds))
    path = stage / staging.LOOK_DIR / name
    staging.publish_png(measure.look(image, bounds), path, _messages()["measured_crop"])
    return {result["look"]: str(path), result["look_box"]: list(bounds)}
