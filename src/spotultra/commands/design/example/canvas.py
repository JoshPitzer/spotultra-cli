from pathlib import Path

from ....core import visual_vocabulary
from ....core.design import constants, measure, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import canvas as framing_canvas
from ....core.design.framing import cleanup as framing_cleanup
from ....core.design.framing import loading as framing_loading
from ....core.design.framing import rounding as framing_rounding
from ....core.design.margins import background as margins_background
from ....core.design.margins import surfaces as margins_surfaces
from . import layers, layout, navigation, staging, texts, transaction


def capture(raw: Path, stage: Path, box: str | None, radius: int | None = None) -> dict:
    image = framing_loading.load(raw)
    candidate: dict = {}
    chosen = framing_boxes.parse_box(box, image.size) if box else framing_canvas.canvas_box(image, candidate)
    if radius is not None:
        canvas, cleanup = framing_rounding.rounded_canvas(image, chosen, radius)
    else:
        canvas, cleanup = (framing_boxes.crop(image, chosen), {}) if box else framing_cleanup.clean_frame_corners(image, chosen, candidate)
    record = staging.manifest(stage)
    transaction.begin(stage, record, "canvas", list(chosen) if box else None, radius=radius)
    staging.publish_png(canvas, stage / constants.CANVAS_FILE, "canvas image")
    _reset(stage, record, ("background", "layers"))
    detail = {"box": list(chosen), "raw_size": list(image.size), "chosen": bool(box)}
    undecided = texts.guidance()["frame_candidate"].get(candidate.get("rejection"))
    if not box and undecided and all(side["outer_depth"] for side in candidate["sides"].values()):
        depths = {side: finding[undecided["depth"]] for side, finding in candidate["sides"].items()}
        inner = [depths["left"], depths["top"], image.size[0] - depths["right"], image.size[1] - depths["bottom"]]
        detail["frame_candidate"] = {"box": inner, "rejection": candidate["rejection"]}
    normalization = image.info.get("input_normalization")
    if normalization:
        detail["input_normalization"] = normalization
        alpha_corners = normalization.get("alpha_corners")
        if alpha_corners and list(chosen) == [0, 0, *image.size] and radius is None:
            cleanup = {**cleanup, "matte": normalization["alpha_matte"], "alpha_corners": alpha_corners}
            cleanup["corners"] = {name: max(cleanup.get("corners", {}).get(name, 0), value) for name, value in alpha_corners.items()}
    if cleanup.get("explicit_frame") or any(cleanup.get("corners", {}).values()):
        detail["frame_cleanup"] = cleanup
    record["targets"]["canvas-content"] = staging.captured(constants.CANVAS_FILE, detail)
    staging.write(stage, record)
    transaction.finish(stage)
    return {"wrote": constants.CANVAS_FILE, **detail}


def background(stage: Path, context: visual_vocabulary.DesignCatalog, colour: str | None = None, surfaces: list[str] | None = None) -> dict:
    canvas = transaction.canvas_image(stage)
    choices = [margins_surfaces.parse_surface(value, canvas.size) for value in surfaces or []]
    base_colour = shades.hex_colour(shades.parse_colour(colour)) if colour is not None else None
    record = staging.manifest(stage)
    cleanup = record["targets"]["canvas-content"].get("frame_cleanup", {})
    image, finding = margins_background.background(canvas, cleanup.get("corners"), cleanup, colour=base_colour, surfaces=choices)
    finding["coverage"] = measure.coverage(canvas, image)
    finding["chosen"] = colour is not None or bool(choices)
    transaction.begin(stage, record, "background", colour=base_colour, surfaces=[transaction.surface_argument(choice) for choice in choices])
    staging.publish_png(image, stage / constants.BACKGROUND_FILE, "background image")
    kept = sorted(name for name, spec in staging.targets().items() if spec["step"] == "layers" and record["targets"][name]["status"] == staging.CAPTURED)
    if not kept:
        _reset(stage, record, ("layers",))
    record["targets"]["canvas-background"] = staging.captured(constants.BACKGROUND_FILE, finding)
    staging.write(stage, record)
    transaction.finish(stage)
    rendered = layers.render(stage, context) if kept else {}
    return {"wrote": constants.BACKGROUND_FILE, **finding, **({"layers_kept": kept, "layers_wrote": rendered.get("wrote", [])} if kept else {})}


def _reset(stage: Path, record: dict, steps: tuple[str, ...]) -> None:
    if "layers" in steps:
        record.pop("text_layout", None)
        staging.discard(stage, layout.OVERLAY_FILE, *navigation.FILES)
        record.pop("layers_run", None)
        record.pop("warnings", None)
        record.pop("resolved_warnings", None)
        record.pop("warning_details", None)
    for name, target in staging.targets().items():
        if target["step"] in steps:
            for asset in record["targets"][name].get("header_assets", {}):
                staging.discard(stage, asset)
            file = record["targets"][name].get("file")
            if file:
                staging.discard(stage, file)
            record["targets"][name] = {"status": staging.PENDING}
