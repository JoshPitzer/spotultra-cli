import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image

from .... import config
from ....core.design import constants, measure, rendering, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import canvas as framing_canvas
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from . import cutouts, readiness, staging, transaction, warning
from .figures import design as figure_design

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["ruler"]


def run(
    raw: Path, stage: Path, box: str | None, crop: bool, raw_image: bool, row: int | None, column: int | None, layer: str | None, profile: str | None
) -> dict:
    if layer:
        if box is not None or (crop and layer.removeprefix("canvas-") != "figures") or raw_image or row is not None or column is not None or profile:
            raise ProjectError("measure --layer inspects a complete saved layer; omit --box, --crop, --raw, --row, --column and --profile")
        return _layer(stage, layer, crop)
    if profile and (not box or row is not None or column is not None):
        raise ProjectError("measure --profile lists the content extent of every row or column of --box; give --box and omit --row and --column")
    canvas_path = stage / constants.CANVAS_FILE
    on_raw = raw_image or not canvas_path.is_file()
    if not on_raw:
        transaction.require(stage)
    image = framing_loading.load(raw if on_raw else canvas_path)
    back_path = stage / constants.BACKGROUND_FILE
    back = framing_loading.load(back_path) if not on_raw and back_path.is_file() else None
    out: dict = {"image": "raw" if on_raw else constants.CANVAS_FILE, "size": list(image.size)}
    if on_raw and image.info.get("input_normalization"):
        out["input_normalization"] = image.info["input_normalization"]
    if row is not None and column is not None:
        raise ProjectError("measure: --row or --column, not both")
    if row is not None or column is not None:
        bounds = framing_boxes.parse_box(box, image.size) if box else (0, 0, *image.size)
        out["line"] = measure.line(image, row, column, bounds)
        if crop:
            out.update(_crop(image, stage, bounds, on_raw))
        return out
    if box:
        chosen = framing_boxes.parse_box(box, image.size)
        out["region"] = measure.region(image, back, chosen, compare_background=True, profile_axis=profile)
        if crop:
            out.update(_crop(image, stage, chosen, on_raw))
        return out
    if on_raw:
        candidate: dict = {}
        chosen_box, colour = framing_canvas.canvas_choice(image, candidate)
        out["frame"] = measure.frame(image, chosen_box, candidate)
        out["canvas_box"] = list(chosen_box)
        out["dominant_colour"] = shades.hex_colour(colour)
    else:
        record = staging.manifest(stage)
        finding = record["targets"]["canvas-background"]
        if back is not None:
            out["canvas_colour"] = finding.get("colour")
            out["background"] = {
                key: finding[key] for key in ("kind", "colour", "bands", "varies_across", "side_surfaces", "coverage", "chosen") if key in finding
            }
            out.update(warning.projection(record))
        else:
            out["dominant_colour"] = shades.hex_colour(shades.canvas_colour(image, (0, 0, *image.size)))
            out["note"] = (
                "run the background step before measuring regions against the backing; "
                "`measure --raw` lists the runs of colour inward from each edge of the raw image"
            )
    if crop:
        out.update(_crop(image, stage, (0, 0, *image.size), on_raw))
    return out


def _layer(stage: Path, layer: str, crop: bool = False) -> dict:
    specs = staging.targets()
    by_layer = {spec["layer"]: name for name, spec in specs.items() if spec["step"] == "layers"}
    name = layer.removeprefix("canvas-")
    if name not in by_layer:
        raise ProjectError(_messages()["unknown_layer"].format(layer=layer, layers=config.listed(by_layer)))
    transaction.require(stage, semantic=True)
    canvas = transaction.canvas_image(stage)
    record = staging.manifest(stage)
    cutouts.derived_excludes(record, specs)
    target = by_layer[name]
    entry = record["targets"][target]
    if entry["status"] != staging.CAPTURED:
        raise ProjectError(f"{target} is {entry['status']}; there is no captured layer to inspect")
    path = stage / f"{target}.png"
    regions = [tuple(box) for box in entry["regions"]]
    excludes = [tuple(box) for box in cutouts.visible_excludes(entry)]
    try:
        data = path.read_bytes()
        with Image.open(BytesIO(data)) as image:
            image.load()
            inspection = rendering.inspect_layer(canvas, image, regions, excludes)
    except (OSError, ValueError) as error:
        raise ProjectError(f"{path}: could not inspect saved layer: {error}") from None
    figure_parts = {}
    if name == "figures":
        coverage = figure_design.coverage(entry)
        figure_parts["coverage"] = coverage
        if crop:
            overlay = stage / staging.LOOK_DIR / "figure-parts.png"
            staging.publish_png(rendering.figure_parts(canvas, coverage), overlay, "figure parts overlay")
            figure_parts["parts_overlay"] = str(overlay)
    generation = transaction.pending(stage)
    return {
        **figure_parts,
        "target": target,
        "file": str(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "regions": [list(box) for box in regions],
        "excludes": [list(box) for box in excludes],
        "elements": entry.get("elements", []),
        "names": entry.get("names", {}),
        "typography": entry.get("typography", {}),
        "design": entry.get("design"),
        "design_samples": entry.get("design_samples", []),
        **({"navigation_files": entry["navigation_files"]} if entry.get("navigation_files") else {}),
        **({"navigation_bounds": entry["navigation_bounds"]} if entry.get("navigation_bounds") else {}),
        "figure_styles": entry.get("figure_styles", []),
        "slicer_styles": entry.get("slicer_styles", []),
        "visual_styles": entry.get("visual_styles", []),
        "control_visuals": entry.get("control_visuals", []),
        "header_visuals": entry.get("header_visuals", []),
        "header_assets": entry.get("header_assets", {}),
        "palette": entry.get("palette"),
        "text_layout": record.get("text_layout"),
        "text_layout_problems": readiness.text_layout_problems(stage, record, specs),
        "inspection": inspection,
        **({"generation_incomplete": generation} if generation else {}),
    }


def _crop(image, stage: Path, bounds, on_raw: bool) -> dict:
    home = stage / staging.LOOK_DIR
    path = home / f"{'raw' if on_raw else 'canvas'}-{'-'.join(str(value) for value in bounds)}.png"
    staging.publish_png(measure.look(image, bounds), path, "measured crop")
    return {"look": str(path), "look_box": list(bounds)}
