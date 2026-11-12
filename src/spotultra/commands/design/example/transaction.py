import json
import shlex
from pathlib import Path

from ....core import storage
from ....core.design import constants, shades
from ....core.design.framing import loading as framing_loading
from ....core.design.framing import rounding as framing_rounding
from ....core.design.margins import surfaces as margins_surfaces
from ....errors import ProjectError
from . import staging

GENERATION_FILE = "generation.json"


def pending(stage: Path) -> dict | None:
    path = stage / GENERATION_FILE
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: invalid image generation record: {e}") from None
    if not isinstance(record, dict) or record.get("action") not in ("canvas", "background", "layers", "render"):
        raise ProjectError(f"{path}: invalid image generation action")
    box = record.get("box")
    if box is not None and (not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box)):
        raise ProjectError(f"{path}: invalid image generation box")
    colour = record.get("colour")
    if colour is not None:
        if record["action"] != "background":
            raise ProjectError(f"{path}: a chosen colour requires background generation")
        shades.parse_colour(colour)
    surfaces = record.get("surfaces", [])
    if not isinstance(surfaces, list) or (surfaces and record["action"] != "background"):
        raise ProjectError(f"{path}: chosen surfaces require background generation")
    for surface in surfaces:
        margins_surfaces.parse_surface(surface)
    radius = record.get("radius")
    if radius is not None:
        if record["action"] != "canvas" or box is None:
            raise ProjectError(f"{path}: a chosen radius requires a canvas box")
        framing_rounding.validate_radius(radius, (box[2] - box[0], box[3] - box[1]))
    return record


def retry(record: dict) -> str:
    if record["action"] == "canvas":
        return (
            "canvas"
            + (" --box " + ",".join(str(value) for value in record["box"]) if record.get("box") else "")
            + (f" --radius {record['radius']}" if record.get("radius") is not None else "")
        )
    if record["action"] == "background":
        return (
            "background"
            + (f" --colour '{record['colour']}'" if record.get("colour") else "")
            + "".join(f" --surface {shlex.quote(surface)}" for surface in record.get("surfaces", []))
        )
    return "render"


def require(stage: Path, semantic: bool = False) -> None:
    record = pending(stage)
    if record and not (semantic and record["action"] in ("layers", "render")):
        raise ProjectError(f"image generation is incomplete: run `example <example> {retry(record)}` before using or reviewing these outputs")


def begin(
    stage: Path,
    record: dict,
    action: str,
    box: list[int] | None = None,
    colour: str | None = None,
    surfaces: list[str] | None = None,
    radius: int | None = None,
) -> None:
    path = stage / GENERATION_FILE
    generation = {"action": action, "started_utc": staging.now(), **({"box": box} if box is not None else {})}
    if colour is not None:
        generation["colour"] = colour
    if surfaces:
        generation["surfaces"] = surfaces
    if radius is not None:
        generation["radius"] = radius
    try:
        storage.atomic_json(path, generation)
    except OSError as e:
        raise ProjectError(f"{path}: could not record incomplete generation: {e}") from None
    record.pop(staging.REVIEWED, None)
    record.pop("text_layout", None)
    staging.write(stage, record)


def finish(stage: Path) -> None:
    path = stage / GENERATION_FILE
    try:
        path.unlink()
    except OSError as e:
        raise ProjectError(f"{path}: could not finish image generation: {e}") from None


def surface_argument(surface: dict) -> str:
    return json.dumps(surface, separators=(",", ":"))


def canvas_image(stage: Path):
    generation = pending(stage)
    if generation and generation["action"] == "canvas":
        require(stage)
    path = stage / constants.CANVAS_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `canvas` step first")
    return framing_loading.load(path)


def background_image(stage: Path):
    path = stage / constants.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `background` step first")
    return framing_loading.load(path)
