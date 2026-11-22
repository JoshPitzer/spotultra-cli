import json
import shlex
from pathlib import Path

from .... import config
from ....core import storage
from ....core.design import constants, shades
from ....core.design.framing import loading as framing_loading
from ....core.design.framing import rounding as framing_rounding
from ....core.design.margins import surfaces as margins_surfaces
from ....errors import ProjectError
from . import staging

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
HELP_PATH = ("help", "commands", "example.yaml")
GENERATION_FILE = constants.records()["stage_files"]["generation"]


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["transaction"]


def pending(stage: Path) -> dict | None:
    records, messages = constants.records(), _messages()
    keys, actions = records["generation"], records["actions"]
    path = stage / records["stage_files"]["generation"]
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(messages["invalid_record"].format(path=path, error=e)) from None
    if not isinstance(record, dict) or record.get(keys["action"]) not in (actions["canvas"], actions["background"], actions["layers"], actions["render"]):
        raise ProjectError(messages["invalid_action"].format(path=path))
    box = record.get(keys["box"])
    if box is not None and (not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box)):
        raise ProjectError(messages["invalid_box"].format(path=path))
    colour = record.get(keys["colour"])
    if colour is not None:
        if record[keys["action"]] != actions["background"]:
            raise ProjectError(messages["colour_background"].format(path=path))
        shades.parse_colour(colour)
    surfaces = record.get(keys["surfaces"], [])
    if not isinstance(surfaces, list) or (surfaces and record[keys["action"]] != actions["background"]):
        raise ProjectError(messages["surfaces_background"].format(path=path))
    for surface in surfaces:
        margins_surfaces.parse_surface(surface)
    radius = record.get(keys["radius"])
    if radius is not None:
        if record[keys["action"]] != actions["canvas"] or box is None:
            raise ProjectError(messages["radius_canvas"].format(path=path))
        framing_rounding.validate_radius(radius, (box[2] - box[0], box[3] - box[1]))
    return record


def retry(record: dict) -> str:
    records, messages = constants.records(), _messages()
    keys, actions, options = records["generation"], records["actions"], config.data(*HELP_PATH)["options"]
    option, quoted = messages["retry_option"], messages["retry_quoted"]
    if record[keys["action"]] == actions["canvas"]:
        separator = constants.framing_data()["box"]["separator"]
        return (
            actions["canvas"]
            + (option.format(option=options["box"], value=separator.join(str(value) for value in record[keys["box"]])) if record.get(keys["box"]) else "")
            + (option.format(option=options["radius"], value=record[keys["radius"]]) if record.get(keys["radius"]) is not None else "")
        )
    if record[keys["action"]] == actions["background"]:
        return (
            actions["background"]
            + (quoted.format(option=options["colour"], value=record[keys["colour"]]) if record.get(keys["colour"]) else "")
            + "".join(option.format(option=options["surface"], value=shlex.quote(surface)) for surface in record.get(keys["surfaces"], []))
        )
    return actions["render"]


def require(stage: Path, semantic: bool = False) -> None:
    records = constants.records()
    actions = records["actions"]
    record = pending(stage)
    if record and not (semantic and record[records["generation"]["action"]] in (actions["layers"], actions["render"])):
        raise ProjectError(_messages()["incomplete"].format(retry=retry(record)))


def begin(
    stage: Path,
    record: dict,
    action: str,
    box: list[int] | None = None,
    colour: str | None = None,
    surfaces: list[str] | None = None,
    radius: int | None = None,
) -> None:
    records = constants.records()
    keys = records["generation"]
    path = stage / records["stage_files"]["generation"]
    generation = {keys["action"]: action, keys["started_utc"]: staging.now(), **({keys["box"]: box} if box is not None else {})}
    if colour is not None:
        generation[keys["colour"]] = colour
    if surfaces:
        generation[keys["surfaces"]] = surfaces
    if radius is not None:
        generation[keys["radius"]] = radius
    try:
        storage.atomic_json(path, generation)
    except OSError as e:
        raise ProjectError(_messages()["record_failed"].format(path=path, error=e)) from None
    record.pop(staging.REVIEWED, None)
    record.pop(records["stage"]["text_layout"], None)
    staging.write(stage, record)


def finish(stage: Path) -> None:
    path = stage / constants.records()["stage_files"]["generation"]
    try:
        path.unlink()
    except OSError as e:
        raise ProjectError(_messages()["finish_failed"].format(path=path, error=e)) from None


def surface_argument(surface: dict) -> str:
    return json.dumps(surface, separators=(",", ":"))


def canvas_image(stage: Path):
    records = constants.records()
    generation = pending(stage)
    if generation and generation[records["generation"]["action"]] == records["actions"]["canvas"]:
        require(stage)
    path = stage / constants.CANVAS_FILE
    if not path.is_file():
        raise ProjectError(_messages()["canvas_missing"].format(path=path))
    return framing_loading.load(path)


def background_image(stage: Path):
    path = stage / constants.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(_messages()["background_missing"].format(path=path))
    return framing_loading.load(path)
