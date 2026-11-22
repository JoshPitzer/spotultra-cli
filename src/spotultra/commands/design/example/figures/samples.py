from ..... import config
from .....core.report import figure_components, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

ROLE_KEYS = {"box", "alignment", "typography"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["figures"]


def layer_elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for element in region["items"]:
            found.setdefault(tuple(element["box"]), element)
    return [found[box] for box in slots.reading_order(list(found))]


def text_role(given: object, card: tuple, name: str) -> dict:
    if not isinstance(given, dict) or set(given) != ROLE_KEYS:
        raise ProjectError(f"--design: figure {name} states exactly box, alignment and typography")
    box = figure_components.box(given["box"])
    if box is None or not figure_components.contains(card, box):
        raise ProjectError(f"--design: figure {name} box must lie inside its measured card: {given['box']} is not inside {list(card)}")
    if given["alignment"] not in ("left", "center", "right"):
        raise ProjectError(f"--design: figure {name} alignment must be left, center or right")
    typography = given["typography"]
    problems = template_text_runs.text_run_problems(typography, require_typography=True)
    if problems:
        raise ProjectError(_messages()["typography"].format(name=name, problems=config.listed(problems)))
    if "color" in typography:
        raise ProjectError(f"--design: figure {name} colour is measured from its box; typography does not set color")
    if typography["fontWeight"] not in ("normal", "bold"):
        raise ProjectError(f"--design: figure {name} fontWeight must be normal or bold")
    if typography.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError(f"--design: figure {name} supports none or underline text decoration")
    if name in ("value", *figure_components.TEXT_ROLES) and (typography["transform"] != "none" or typography["character_spacing"]):
        raise ProjectError("--design: dynamic figure values and component text require transform none and empty character_spacing")
    return {
        "box": list(box),
        "alignment": given["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **typography},
    }


def part_key(card, box) -> str:
    return f"{box[0] - card[0]}_{box[1] - card[1]}_{box[2] - box[0]}_{box[3] - box[1]}"


def part_boxes(element: dict) -> dict:
    card = element["box"]
    return {f"p{part_key(card, part['box'])}": part["box"] for part in element.get("parts", [])}


def primary_role(box, design):
    return next((name for name in ("value", "label") if design.get(name) and figure_components.contains(design[name]["box"], box)), None)
