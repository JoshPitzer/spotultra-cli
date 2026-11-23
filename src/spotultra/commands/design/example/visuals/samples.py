import math

from ..... import config
from .....core.design import shades
from .....core.report import pbir, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"
ROLE_KEYS = {config.data(RECORDS_DIR, RECORDS_FILE)["visual_role"][name] for name in ("box", "alignment", "typography")}
SURFACE_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["visual_surface"].values())
SHADOW_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["visual_shadow"].values())


def records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["visuals"]


def panels(entry: dict) -> list[dict]:
    keys = records()
    found = {}
    for region in entry.get(keys["target"]["elements"], []):
        for item in region[keys["element_group"]["items"]]:
            found.setdefault(tuple(item[keys["element"]["box"]]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def boxed(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def sampled(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = boxed(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(messages()["sample_box"].format(name=name, value=value, parent=list(parent)))
    return list(box)


def outlined(value: object, parent: tuple, name: str) -> dict | None:
    if value is None:
        return None
    texts, keys = messages(), records()["visual_outline"]
    if not isinstance(value, dict) or set(value) != set(keys.values()):
        raise ProjectError(texts["outline"].format(name=name))
    edges = value[keys["edges"]]
    supported = tuple(records()["visual_edges"].values())
    if not isinstance(edges, list) or not edges or any(edge not in supported for edge in edges) or len(set(edges)) != len(edges):
        raise ProjectError(texts["edges"])
    width = value[keys["width"]]
    if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        raise ProjectError(texts["outline_width"])
    sample = sampled(value[keys["color"]], parent, texts["outline_colour_name"].format(name=name))
    if sample is None:
        raise ProjectError(texts["outline_colour"])
    return {keys["edges"]: [edge for edge in supported if edge in edges], keys["color"]: sample, keys["width"]: width}


def text_role(value: object, parent: tuple, name: str, background: bool = False) -> dict:
    texts, role, vocab = messages(), records()["visual_role"], pbir.names()
    style_keys, named = vocab["text_style"], vocab["text_style_values"]
    keys = ROLE_KEYS | ({role["background"], role["outline"]} if background else set())
    if not isinstance(value, dict) or set(value) != keys:
        raise ProjectError(texts["role_keys"].format(name=name, keys=config.listed(sorted(keys))))
    box = sampled(value[role["box"]], parent, name)
    if box is None:
        raise ProjectError(texts["text_box"].format(name=name))
    if value[role["alignment"]] not in vocab["alignment_values"].values():
        raise ProjectError(texts["alignment"].format(name=name))
    style = value[role["typography"]]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(texts["typography"].format(name=name, problems=config.listed(problems)))
    if style_keys["color"] in style:
        raise ProjectError(texts["colour"].format(name=name))
    if style[style_keys["font_weight"]] not in (named["normal"], named["bold"]) or style.get(style_keys["text_decoration"], named["none"]) not in (
        named["none"],
        named["underline"],
    ):
        raise ProjectError(texts["weight"])
    if style["transform"] != config.data(*pbir.VALUES_PATH)["text"]["transforms"]["none"] or style["character_spacing"]:
        raise ProjectError(texts["dynamic_text"])
    return {
        role["box"]: box,
        role["alignment"]: value[role["alignment"]],
        role["typography"]: {style_keys["font_style"]: named["normal"], style_keys["text_decoration"]: named["none"], **style},
        **(
            {
                role["background"]: sampled(value[role["background"]], parent, texts["background_name"].format(name=name)),
                role["outline"]: outlined(value[role["outline"]], parent, name),
            }
            if background
            else {}
        ),
    }


def shadowed(value: object, size=None):
    if value is False:
        return False
    texts, keys = messages(), records()["visual_shadow"]
    if not isinstance(value, dict) or set(value) != SHADOW_KEYS:
        raise ProjectError(texts["shadow"])
    evidence = boxed(value[keys["evidence"]])
    if evidence is None or min(evidence) < 0 or (size and (evidence[2] > size[0] or evidence[3] > size[1])):
        raise ProjectError(texts["shadow_evidence"])
    if value[keys["position"]] not in pbir.names()["visual_shadow_values"]["positions"]:
        raise ProjectError(texts["shadow_position"])
    for name in ("angle", "blur", "distance", "spread", "transparency"):
        number = value[keys[name]]
        if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
            raise ProjectError(texts["shadow_number"].format(key=keys[name]))
    if value[keys["angle"]] > 360 or value[keys["transparency"]] >= 100:
        raise ProjectError(texts["shadow_range"])
    if not isinstance(value[keys["color"]], str):
        raise ProjectError(texts["shadow_colour"])
    try:
        color = shades.hex_colour(shades.parse_colour(value[keys["color"]]))
    except ProjectError as error:
        raise ProjectError(texts["shadow_colour_error"].format(error=error)) from None
    return {**value, keys["evidence"]: list(evidence), keys["color"]: color}


def panel_surface(value: object, parent: tuple, size=None) -> dict:
    texts, keys = messages(), records()["visual_surface"]
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError(texts["surface"])
    if any(type(value[keys[name]]) is not int or value[keys[name]] < 0 for name in ("radius", "padding")):
        raise ProjectError(texts["surface_sizes"])
    if value[keys["radius"]] > min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError(texts["surface_radius"])
    shared = config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]
    return {
        keys["background"]: sampled(value[keys["background"]], parent, shared["surface_background_name"]),
        keys["border"]: sampled(value[keys["border"]], parent, shared["surface_border_name"]),
        **{keys[name]: value[keys[name]] for name in ("radius", "padding")},
        keys["shadow"]: shadowed(value[keys["shadow"]], size),
    }
