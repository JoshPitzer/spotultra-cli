from pathlib import Path

from .... import config
from ....core import visual_vocabulary
from ....core.design import constants, measure, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.design.framing import canvas as framing_canvas
from ....core.design.framing import cleanup as framing_cleanup
from ....core.design.framing import loading as framing_loading
from ....core.design.framing import rounding as framing_rounding
from ....core.design.margins import background as margins_background
from ....core.design.margins import surfaces as margins_surfaces
from . import layers, navigation, staging, texts, transaction

RECORDS_FILE = "records.yaml"
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
DESIGN_DIR = "design"
FRAMING_FILE = "framing.yaml"


def _records() -> dict:
    return config.data(texts.TEXT_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["canvas"]


def _framing() -> dict:
    return config.data(DESIGN_DIR, FRAMING_FILE)


def capture(raw: Path, stage: Path, box: str | None, radius: int | None = None) -> dict:
    records, framing = _records(), _framing()
    actions, keys = records["actions"], records["target"]
    diagnostics, depth_keys, sides = framing["diagnostics"], framing["finding"], framing["sides"]
    image = framing_loading.load(raw)
    candidate: dict = {}
    chosen = framing_boxes.parse_box(box, image.size) if box else framing_canvas.canvas_box(image, candidate)
    if radius is not None:
        canvas, cleanup = framing_rounding.rounded_canvas(image, chosen, radius)
    else:
        canvas, cleanup = (framing_boxes.crop(image, chosen), {}) if box else framing_cleanup.clean_frame_corners(image, chosen, candidate)
    record = staging.manifest(stage)
    transaction.begin(stage, record, actions["canvas"], list(chosen) if box else None, radius=radius)
    staging.publish_png(canvas, stage / constants.CANVAS_FILE, _messages()["canvas_image"])
    _reset(stage, record, (actions["background"], actions["layers"]))
    detail = {keys["box"]: list(chosen), keys["raw_size"]: list(image.size), keys["chosen"]: bool(box)}
    undecided = texts.guidance()["frame_candidate"].get(candidate.get(diagnostics["rejection"]))
    if not box and undecided and all(side[depth_keys["outer_depth"]] for side in candidate[diagnostics["sides"]].values()):
        depths = {side: finding[undecided["depth"]] for side, finding in candidate[diagnostics["sides"]].items()}
        inner = [depths[sides["left"]], depths[sides["top"]], image.size[0] - depths[sides["right"]], image.size[1] - depths[sides["bottom"]]]
        detail[keys["frame_candidate"]] = {diagnostics["box"]: inner, diagnostics["rejection"]: candidate[diagnostics["rejection"]]}
    normalization = image.info.get(keys["input_normalization"])
    cleanup_keys, normalization_keys = records["frame_cleanup"], records["input_normalization"]
    if normalization:
        detail[keys["input_normalization"]] = normalization
        alpha_corners = normalization.get(normalization_keys["alpha_corners"])
        if alpha_corners and list(chosen) == [0, 0, *image.size] and radius is None:
            cleanup = {**cleanup, cleanup_keys["matte"]: normalization[normalization_keys["alpha_matte"]], cleanup_keys["alpha_corners"]: alpha_corners}
            cleanup[cleanup_keys["corners"]] = {
                name: max(cleanup.get(cleanup_keys["corners"], {}).get(name, 0), value) for name, value in alpha_corners.items()
            }
    if cleanup.get(cleanup_keys["explicit_frame"]) or any(cleanup.get(cleanup_keys["corners"], {}).values()):
        detail[keys["frame_cleanup"]] = cleanup
    record[records["stage"]["targets"]]["canvas-content"] = staging.captured(constants.CANVAS_FILE, detail)
    staging.write(stage, record)
    transaction.finish(stage)
    return {records["result"]["wrote"]: constants.CANVAS_FILE, **detail}


def background(stage: Path, context: visual_vocabulary.DesignCatalog, colour: str | None = None, surfaces: list[str] | None = None) -> dict:
    records = _records()
    actions, targets, keys, result = records["actions"], records["stage"]["targets"], records["target"], records["result"]
    canvas = transaction.canvas_image(stage)
    choices = [margins_surfaces.parse_surface(value, canvas.size) for value in surfaces or []]
    base_colour = shades.hex_colour(shades.parse_colour(colour)) if colour is not None else None
    record = staging.manifest(stage)
    cleanup = record[targets]["canvas-content"].get(keys["frame_cleanup"], {})
    image, finding = margins_background.background(canvas, cleanup.get(records["frame_cleanup"]["corners"]), cleanup, colour=base_colour, surfaces=choices)
    finding[keys["coverage"]] = measure.coverage(canvas, image)
    finding[keys["chosen"]] = colour is not None or bool(choices)
    transaction.begin(stage, record, actions["background"], colour=base_colour, surfaces=[transaction.surface_argument(choice) for choice in choices])
    staging.publish_png(image, stage / constants.BACKGROUND_FILE, _messages()["background_image"])
    kept = sorted(
        name for name, spec in staging.targets().items() if spec["step"] == actions["layers"] and record[targets][name][keys["status"]] == staging.CAPTURED
    )
    if not kept:
        _reset(stage, record, (actions["layers"],))
    record[targets]["canvas-background"] = staging.captured(constants.BACKGROUND_FILE, finding)
    staging.write(stage, record)
    transaction.finish(stage)
    rendered = layers.render(stage, context) if kept else {}
    return {
        result["wrote"]: constants.BACKGROUND_FILE,
        **finding,
        **({result["layers_kept"]: kept, result["layers_wrote"]: rendered.get(result["wrote"], [])} if kept else {}),
    }


def _reset(stage: Path, record: dict, steps: tuple[str, ...]) -> None:
    records = _records()
    held, keys = records["stage"], records["target"]
    if records["actions"]["layers"] in steps:
        record.pop(held["text_layout"], None)
        staging.discard(stage, records["stage_files"]["text_layout"], *navigation.FILES)
        record.pop(held["layers_run"], None)
        record.pop(held["warnings"], None)
        record.pop(held["resolved_warnings"], None)
        record.pop(held["warning_details"], None)
    for name, target in staging.targets().items():
        if target["step"] in steps:
            for asset in record[held["targets"]][name].get(keys["header_assets"], {}):
                staging.discard(stage, asset)
            file = record[held["targets"]][name].get(keys["file"])
            if file:
                staging.discard(stage, file)
            record[held["targets"]][name] = {keys["status"]: staging.PENDING}
