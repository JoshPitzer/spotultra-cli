from ..... import config
from .....core.report import figure_components
from .....errors import ProjectError
from . import components, samples

CHOICE_KEYS = {"box", "radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position", "value", "label"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["figures"]


def coverage(entry: dict) -> list[dict]:
    try:
        valid = validate(entry, entry["design"]) if entry.get("design") else []
    except ProjectError:
        valid = []
    designs = {tuple(item["box"]): item for item in valid}
    result = []
    for element in samples.layer_elements(entry):
        design = designs.get(tuple(element["box"]), {})
        claimed = {part: child["role"] for child in design.get("components", []) for part in child["parts"]}
        records = [
            {"id": part, "short_id": str(index), "box": list(box), "assignment": claimed.get(part) or samples.primary_role(box, design)}
            for index, (part, box) in enumerate(samples.part_boxes(element).items(), 1)
        ]
        result.append(
            {
                "box": list(element["box"]),
                "parts": records,
                "unassigned": [record["id"] for record in records if record["assignment"] is None],
                "unsupported": [record["id"] for record in records if record["assignment"] == "unsupported"],
                "unsupported_components": [
                    {key: child[key] for key in ("id", "box", "reason")} for child in design.get("components", []) if child["role"] == "unsupported"
                ],
            }
        )
    return result


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured figures layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for figures is a list of complete per-card designs")
    cards = {tuple(element["box"]): element for element in samples.layer_elements(entry)}
    chosen = {}
    for item in given:
        if not isinstance(item, dict) or set(item) - {"components"} != CHOICE_KEYS:
            raise ProjectError(_messages()["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
        box = figure_components.box(item["box"])
        if box is None or box not in cards:
            raise ProjectError("--design: each figure box must name a measured card")
        if box in chosen:
            raise ProjectError("--design: each figure card is stated once; duplicate box")
        if any(type(item[key]) is not int or item[key] < 0 for key in ("radius", "padding", "spacing")):
            raise ProjectError("--design: figure radius, padding and spacing must be whole numbers zero or above")
        if item["radius"] > min(box[2] - box[0], box[3] - box[1]) // 2:
            raise ProjectError("--design: figure radius must fit inside its card")
        if type(item["shadow"]) is not bool:
            raise ProjectError("--design: figure shadow must be true or false")
        if item["vertical_alignment"] not in ("top", "middle", "bottom"):
            raise ProjectError("--design: figure vertical_alignment must be top, middle or bottom")
        if item["label_position"] not in ("belowValue", "aboveValue"):
            raise ProjectError("--design: figure label_position must be belowValue or aboveValue")
        value = samples.text_role(item["value"], box, "value")
        label = samples.text_role(item["label"], box, "label") if item["label"] is not None else None
        if label:
            upper, lower = (value, label) if item["label_position"] == "belowValue" else (label, value)
            if upper["box"][3] > lower["box"][1]:
                raise ProjectError("--design: figure value and label boxes must be separate and agree with label_position")
        chosen[box] = {
            "box": list(box),
            **{key: item[key] for key in ("radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position")},
            "value": value,
            "label": label,
        }
        if "components" in item:
            chosen[box]["components"] = components.validated_components(item["components"], cards[box], chosen[box])
    if set(chosen) != set(cards):
        raise ProjectError("--design: state every current figure card exactly once")
    return [chosen[box] for box in cards]


def suggest(entry: dict) -> dict:
    measured = samples.layer_elements(entry)
    return {
        "value": [
            {
                "box": list(item["box"]),
                "radius": None,
                "shadow": None,
                "padding": None,
                "spacing": None,
                "vertical_alignment": None,
                "label_position": None,
                "value": None,
                "label": None,
            }
            for item in measured
        ],
        "candidates": measured,
        "coverage": coverage(entry),
        "component_roles": list(figure_components.ROLES),
        "uncertainties": ["figure_design"],
    }
