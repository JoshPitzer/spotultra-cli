import hashlib
import json

from ..core.design import elements
from ..core.report import controls, figure_components, pbir, slots, theme
from ..errors import ProjectError

CHOICE_KEYS = {"box", "radius", "shadow", "padding", "spacing", "vertical_alignment", "label_position", "value", "label"}
ROLE_KEYS = {"box", "alignment", "typography"}


def _elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for element in region["items"]:
            found.setdefault(tuple(element["box"]), element)
    return [found[box] for box in slots.reading_order(list(found))]


def _role(given: object, card: tuple, name: str) -> dict:
    if not isinstance(given, dict) or set(given) != ROLE_KEYS:
        raise ProjectError(f"--design: figure {name} states exactly box, alignment and typography")
    box = figure_components.box(given["box"])
    if box is None or not figure_components.contains(card, box):
        raise ProjectError(f"--design: figure {name} box must lie inside its measured card: {given['box']} is not inside {list(card)}")
    if given["alignment"] not in ("left", "center", "right"):
        raise ProjectError(f"--design: figure {name} alignment must be left, center or right")
    typography = given["typography"]
    problems = theme.text_run_problems(typography, require_typography=True)
    if problems:
        raise ProjectError(f"--design: figure {name} typography: {'; '.join(problems)}")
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


def _coordinates(card, box) -> str:
    return f"{box[0] - card[0]}_{box[1] - card[1]}_{box[2] - box[0]}_{box[3] - box[1]}"


def _parts(element: dict) -> dict:
    card = element["box"]
    return {f"p{_coordinates(card, part['box'])}": part["box"] for part in element.get("parts", [])}


def _primary_assignment(box, design):
    return next((name for name in ("value", "label") if design.get(name) and figure_components.contains(design[name]["box"], box)), None)


def coverage(entry: dict) -> list[dict]:
    try:
        valid = validate(entry, entry["design"]) if entry.get("design") else []
    except ProjectError:
        valid = []
    designs = {tuple(item["box"]): item for item in valid}
    result = []
    for element in _elements(entry):
        design = designs.get(tuple(element["box"]), {})
        claimed = {part: child["role"] for child in design.get("components", []) for part in child["parts"]}
        records = [
            {"id": part, "short_id": str(index), "box": list(box), "assignment": claimed.get(part) or _primary_assignment(box, design)}
            for index, (part, box) in enumerate(_parts(element).items(), 1)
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


def _component_sample(given: dict, name: str, box: tuple) -> list[int]:
    sample = figure_components.box(given.get(name))
    if sample is None or not figure_components.contains(box, sample):
        raise ProjectError(f"--design: figure component {name} must be a sample box inside its component")
    return list(sample)


def _components(given: object, element: dict, design: dict) -> list[dict]:
    if not isinstance(given, list):
        raise ProjectError("--design: figure components must be a list")
    measured = _parts(element)
    claimed = {part for part, box in measured.items() if _primary_assignment(box, design)}
    found = {}
    for component in given:
        if not isinstance(component, dict) or component.get("role") not in figure_components.ROLES:
            raise ProjectError(f"--design: figure component role must be one of {', '.join(figure_components.ROLES)}")
        role = component["role"]
        keys = {"role", "box", "parts", "id"}
        if role in figure_components.TEXT_ROLES:
            keys.update(("alignment", "typography", "ink"))
        if role in ("status", "decoration", "progress"):
            keys.add("fill")
        if role == "status":
            keys.add("radius")
        if role == "progress":
            keys.add("track")
        if role == "unsupported":
            keys.add("reason")
        if set(component) - keys:
            raise ProjectError(f"--design: figure component {role} accepts only {', '.join(sorted(keys))}")
        box = figure_components.box(component.get("box"))
        if box is None or not figure_components.contains(element["box"], box):
            raise ProjectError(f"--design: figure component {role} box must lie inside its card: {component.get('box')} is not inside {list(element['box'])}")
        identity = component.get("id", f"{role}_{_coordinates(element['box'], box)}")
        if not isinstance(identity, str) or not controls.IDENTIFIER.fullmatch(identity) or identity in found:
            raise ProjectError("--design: each figure component id must be a unique identifier within its card")
        parts = component.get("parts")
        if not isinstance(parts, list) or any(not isinstance(part, str) or part not in measured for part in parts):
            raise ProjectError(f"--design: figure component {identity} parts must be a list of current detected part ids")
        for part in parts:
            if part in claimed or not figure_components.contains(box, measured[part]):
                raise ProjectError(f"--design: figure part {part} must be assigned once and lie inside component {identity}")
            claimed.add(part)
        child = {"role": role, "box": list(box), "parts": list(parts), "id": identity}
        if role in figure_components.TEXT_ROLES:
            base = design["value"] if role == "comparison_value" else design["label"] or design["value"]
            child.update(_role({key: component.get(key, base[key]) for key in ROLE_KEYS}, tuple(element["box"]), role))
            if "ink" in component:
                child["ink"] = _component_sample(component, "ink", box)
        if "fill" in component or role == "progress":
            child["fill"] = _component_sample(component, "fill", box)
        if role == "progress":
            child["track"] = _component_sample(component, "track", box)
        if role == "status":
            radius = component.get("radius", 0)
            if type(radius) is not int or not 0 <= radius <= min(box[2] - box[0], box[3] - box[1]) // 2:
                raise ProjectError("--design: figure status radius must be a nonnegative whole pixel count that fits inside its box")
            child["radius"] = radius
        if role == "unsupported":
            reason = component.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ProjectError("--design: an unsupported figure component requires a reason")
            child["reason"] = reason.strip()
        found[identity] = child
    return list(found.values())


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured figures layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for figures is a list of complete per-card designs")
    cards = {tuple(element["box"]): element for element in _elements(entry)}
    chosen = {}
    for item in given:
        if not isinstance(item, dict) or set(item) - {"components"} != CHOICE_KEYS:
            raise ProjectError(f"--design: each figure states {', '.join(sorted(CHOICE_KEYS))}")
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
        value = _role(item["value"], box, "value")
        label = _role(item["label"], box, "label") if item["label"] is not None else None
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
            chosen[box]["components"] = _components(item["components"], cards[box], chosen[box])
    if set(chosen) != set(cards):
        raise ProjectError("--design: state every current figure card exactly once")
    return [chosen[box] for box in cards]


def suggest(entry: dict) -> dict:
    measured = _elements(entry)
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


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in _elements(entry)
    ]
    source = {"design": entry.get("design"), "elements": measured}
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("figure_styles_source") != fingerprint(entry):
        out.append("figure styles are missing or stale for the current staged design")
    records = entry.get("figure_styles")
    if not isinstance(records, list):
        return [*out, "figure styles must be a list of measured card boxes and compiled styles"]
    expected = {tuple(item["box"]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {"box", "style"} or figure_components.box(item["box"]) not in expected:
            out.append("figure styles must name only current measured card boxes")
            continue
        box = tuple(item["box"])
        if box in seen:
            out.append("figure styles must name each card once")
        seen.add(box)
        style = item["style"]
        components = expected[box].get("components", [])
        extras = {"components", "value_box", "label_box"} if components else set()
        if not isinstance(style, dict) or set(style) != {"objects", "container", "label_text", *extras}:
            out.append("each compiled figure style must contain objects, container and label_text")
            continue
        component_problems = figure_components.problems(style, box)
        out.extend(component_problems)
        if components and not component_problems:
            names = ("id", "role", "box")
            planned = [[child[k] for k in names] for child in components]
            compiled = [[child[k] for k in names] for child in style["components"]]
            label = expected[box]["label"]
            if compiled != planned or style["value_box"] != expected[box]["value"]["box"] or style["label_box"] != (label and label["box"]):
                out.append("compiled figure components must preserve the reviewed roles and geometry")
        for part in ("objects", "container"):
            out += theme._object_problems(f"figure.{part}", style[part])
        label = style["label_text"]
        if not isinstance(label, dict) or set(label) != {"transform", "character_spacing"}:
            out.append("compiled figure label_text must contain transform and character_spacing")
        else:
            out += theme.text_run_problems(label)
    if seen != set(expected):
        out.append("figure styles must cover exactly the current figure cards")
    return out


def _text_properties(role: dict, canvas) -> dict:
    look = elements.look(canvas, tuple(role["box"]))
    typography = role["typography"]
    weight = typography["fontWeight"]
    return {
        "fontFamily": typography["fontFamily"],
        "fontSize": pbir.points(typography["fontSize"]),
        "fontColor": {"solid": look.get("ink", look["fill"])},
        "bold": weight == "bold",
        "italic": typography["fontStyle"] in ("italic", "oblique"),
        "underline": typography["textDecoration"] == "underline",
        "horizontalAlignment": role["alignment"],
    }


def _entry(properties: dict) -> list[dict]:
    return [{"properties": properties, "selector": {"id": "default"}}]


def _compiled_child(component: dict, canvas) -> dict:
    child = {key: component[key] for key in ("role", "box", "id")}
    role = child["role"]
    if role in figure_components.TEXT_ROLES:
        child["text"] = _text_properties(component, canvas)
        if "ink" in component:
            child["text"]["fontColor"] = {"solid": elements.look(canvas, tuple(component["ink"]))["fill"]}
    if role in ("status", "decoration", "progress"):
        child["fill"] = elements.look(canvas, tuple(component.get("fill", component["box"])))["fill"]
    if role == "progress":
        child["track"] = elements.look(canvas, tuple(component["track"]))["fill"]
    if role == "status":
        child["radius"] = component["radius"]
    if role == "unsupported":
        child["reason"] = component["reason"]
    return child


def materialize(entry: dict, canvas) -> list[dict]:
    designs = validate(entry, entry.get("design"))
    found = []
    for chosen in designs:
        look = elements.look(canvas, tuple(chosen["box"]))
        radius, padding, label = chosen["radius"], chosen["padding"], chosen["label"]
        objects = {
            "value": _entry(_text_properties(chosen["value"], canvas)),
            "label": _entry(
                {
                    "show": label is not None,
                    "position": chosen["label_position"],
                    "matchValueAlignment": False,
                    **(_text_properties(label, canvas) if label else {}),
                }
            ),
            "spacing": _entry({"verticalSpacing": chosen["spacing"]}),
            "padding": _entry({"paddingUniform": padding, "paddingIndividual": False}),
            "layout": _entry(
                {
                    "alignment": chosen["vertical_alignment"],
                    "paddingUniform": 0,
                    "paddingIndividual": False,
                    "backgroundShow": True,
                    "backgroundFillColor": {"solid": look["fill"]},
                    "backgroundTransparency": 0,
                }
            ),
            "fillCustom": _entry({"show": True, "fillColor": {"solid": look["fill"]}, "transparency": 0}),
            "shapeCustomRectangle": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            "outline": _entry({"show": False}),
            "shadowCustom": _entry({"show": chosen["shadow"]}),
        }
        container = {
            "background": [{"properties": {"show": True, "color": {"solid": look["fill"]}, "transparency": 0}}],
            "border": [
                {"properties": {"show": bool(look.get("outline")), "radius": radius, **({"color": {"solid": look["outline"]}} if look.get("outline") else {})}}
            ],
            "dropShadow": [{"properties": {"show": chosen["shadow"]}}],
            "padding": _entry({side: 0 for side in ("left", "top", "right", "bottom")}),
        }
        found.append(
            {
                "box": list(chosen["box"]),
                "style": {
                    "objects": objects,
                    "container": container,
                    "label_text": {
                        key: label["typography"][key] if label else ("none" if key == "transform" else "") for key in ("transform", "character_spacing")
                    },
                },
            }
        )
        if chosen.get("components"):
            found[-1]["style"].update(
                components=[_compiled_child(component, canvas) for component in chosen["components"]],
                value_box=list(chosen["value"]["box"]),
                label_box=list(label["box"]) if label else None,
            )
    return found
