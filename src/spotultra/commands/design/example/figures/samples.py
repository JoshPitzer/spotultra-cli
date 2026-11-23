from ..... import config
from .....core.report import figure_components, pbir, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"
ROLE_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["figure_role"].values())


def records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["figures"]


def layer_elements(entry: dict) -> list[dict]:
    keys = records()
    found = {}
    for region in entry.get(keys["target"]["elements"], []):
        for element in region[keys["element_group"]["items"]]:
            found.setdefault(tuple(element[keys["element"]["box"]]), element)
    return [found[box] for box in slots.reading_order(list(found))]


def text_role(given: object, card: tuple, name: str) -> dict:
    keys, texts, vocab = records(), messages(), pbir.names()
    role_keys, style_keys, named = keys["figure_role"], vocab["text_style"], vocab["text_style_values"]
    if not isinstance(given, dict) or set(given) != ROLE_KEYS:
        raise ProjectError(texts["role_keys"].format(name=name))
    box = figure_components.box(given[role_keys["box"]])
    if box is None or not figure_components.contains(card, box):
        raise ProjectError(texts["role_box"].format(name=name, box=given[role_keys["box"]], card=list(card)))
    if given[role_keys["alignment"]] not in vocab["alignment_values"].values():
        raise ProjectError(texts["alignment"].format(name=name))
    typography = given[role_keys["typography"]]
    problems = template_text_runs.text_run_problems(typography, require_typography=True)
    if problems:
        raise ProjectError(texts["typography"].format(name=name, problems=config.listed(problems)))
    if style_keys["color"] in typography:
        raise ProjectError(texts["colour"].format(name=name))
    if typography[style_keys["font_weight"]] not in (named["normal"], named["bold"]):
        raise ProjectError(texts["weight"].format(name=name))
    if typography.get(style_keys["text_decoration"], named["none"]) not in (named["none"], named["underline"]):
        raise ProjectError(texts["decoration"].format(name=name))
    none = config.data(*pbir.VALUES_PATH)["text"]["transforms"]["none"]
    if name in (keys["figure_design"]["value"], *figure_components.TEXT_ROLES) and (typography["transform"] != none or typography["character_spacing"]):
        raise ProjectError(texts["dynamic_text"])
    return {
        role_keys["box"]: list(box),
        role_keys["alignment"]: given[role_keys["alignment"]],
        role_keys["typography"]: {style_keys["font_style"]: named["normal"], style_keys["text_decoration"]: named["none"], **typography},
    }


def part_key(card, box) -> str:
    return records()["figure_ids"]["part_key"].format(left=box[0] - card[0], top=box[1] - card[1], width=box[2] - box[0], height=box[3] - box[1])


def part_boxes(element: dict) -> dict:
    keys, part = records()["element"], records()["figure_ids"]["part"]
    card = element[keys["box"]]
    return {part.format(key=part_key(card, found[keys["box"]])): found[keys["box"]] for found in element.get(keys["parts"], [])}


def primary_role(box, design):
    keys, role_box = records()["figure_design"], records()["figure_role"]["box"]
    return next((keys[name] for name in ("value", "label") if design.get(keys[name]) and figure_components.contains(design[keys[name]][role_box], box)), None)
