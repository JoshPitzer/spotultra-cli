from ..... import config, datafiles
from .....core.report import figure_components, pbir
from .....core.report.layout import bounds
from .....errors import ProjectError
from .. import measurements
from . import components, samples
from .samples import messages, records

CHOICE_KEYS = {
    records()["figure_design"][name] for name in ("box", "radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position", "value", "label")
}


def coverage(entry: dict) -> list[dict]:
    keys = records()
    element_keys, part_keys, card_keys, child_keys = keys["element"], keys["figure_part"], keys["figure_card"], keys["figure_component"]
    choice = keys["figure_design"]
    unsupported = config.data(*datafiles.REPORT_FIGURES)["roles"]["unsupported"]
    try:
        valid = validate(entry, entry[keys["target"]["design"]]) if entry.get(keys["target"]["design"]) else []
    except ProjectError:
        valid = []
    designs = {tuple(item[choice["box"]]): item for item in valid}
    result = []
    for element in measurements.layer_elements(entry):
        design = designs.get(tuple(element[element_keys["box"]]), {})
        claimed = {part: child[child_keys["role"]] for child in design.get(choice["components"], []) for part in child[child_keys["parts"]]}
        parts = [
            {
                part_keys["id"]: part,
                part_keys["short_id"]: str(index),
                element_keys["box"]: list(box),
                part_keys["assignment"]: claimed.get(part) or samples.primary_role(box, design),
            }
            for index, (part, box) in enumerate(samples.part_boxes(element).items(), 1)
        ]
        result.append(
            {
                element_keys["box"]: list(element[element_keys["box"]]),
                element_keys["parts"]: parts,
                card_keys["unassigned"]: [part[part_keys["id"]] for part in parts if part[part_keys["assignment"]] is None],
                card_keys["unsupported"]: [part[part_keys["id"]] for part in parts if part[part_keys["assignment"]] == unsupported],
                card_keys["unsupported_components"]: [
                    {key: child[key] for key in (child_keys["id"], child_keys["box"], child_keys["reason"])}
                    for child in design.get(choice["components"], [])
                    if child[child_keys["role"]] == unsupported
                ],
            }
        )
    return result


def validate(entry: dict, given: object) -> list[dict]:
    keys, texts, vocab = records(), messages(), pbir.names()
    choice, role_box = keys["figure_design"], keys["figure_role"]["box"]
    aligned, positions = vocab["vertical_alignment_values"], vocab["label_position_values"]
    if entry.get(keys["target"]["status"]) != keys["statuses"]["captured"]:
        raise ProjectError(texts["not_captured"])
    if not isinstance(given, list):
        raise ProjectError(texts["not_list"])
    cards = {tuple(element[keys["element"]["box"]]): element for element in measurements.layer_elements(entry)}
    chosen = {}
    for item in given:
        if not isinstance(item, dict) or set(item) - {choice["components"]} != CHOICE_KEYS:
            raise ProjectError(texts["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
        box = bounds(item[choice["box"]])
        if box is None or box not in cards:
            raise ProjectError(texts["card_box"])
        if box in chosen:
            raise ProjectError(texts["card_once"])
        if any(type(item[choice[key]]) is not int or item[choice[key]] < 0 for key in ("radius", "padding", "spacing")):
            raise ProjectError(texts["sizes"])
        if item[choice["radius"]] > min(box[2] - box[0], box[3] - box[1]) // 2:
            raise ProjectError(texts["radius"])
        if type(item[choice["shadow"]]) is not bool:
            raise ProjectError(texts["shadow"])
        if item[choice["vertical_alignment"]] not in (aligned["top"], aligned["middle"], aligned["bottom"]):
            raise ProjectError(texts["vertical_alignment"])
        if item[choice["label_position"]] not in (positions["below_value"], positions["above_value"]):
            raise ProjectError(texts["label_position"])
        value = samples.text_role(item[choice["value"]], box, choice["value"])
        label = samples.text_role(item[choice["label"]], box, choice["label"]) if item[choice["label"]] is not None else None
        if label:
            upper, lower = (value, label) if item[choice["label_position"]] == positions["below_value"] else (label, value)
            if upper[role_box][3] > lower[role_box][1]:
                raise ProjectError(texts["value_label"])
        chosen[box] = {
            choice["box"]: list(box),
            **{choice[key]: item[choice[key]] for key in ("radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position")},
            choice["value"]: value,
            choice["label"]: label,
        }
        if choice["components"] in item:
            chosen[box][choice["components"]] = components.validated_components(item[choice["components"]], cards[box], chosen[box])
    if set(chosen) != set(cards):
        raise ProjectError(texts["coverage"])
    return [chosen[box] for box in cards]


def suggest(entry: dict) -> dict:
    keys = records()
    choice, design = keys["design_choice"], keys["figure_design"]
    measured = measurements.layer_elements(entry)
    empty = ("radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position", "value", "label")
    return {
        choice["value"]: [{design["box"]: list(item[keys["element"]["box"]]), **{design[name]: None for name in empty}} for item in measured],
        choice["candidates"]: measured,
        choice["coverage"]: coverage(entry),
        choice["component_roles"]: list(figure_components.ROLES),
        choice["uncertainties"]: ["figure_design"],
    }
