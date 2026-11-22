from ..... import config
from .....core.report import controls, figure_components
from .....errors import ProjectError
from . import samples

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["figures"]


def _component_sample(given: dict, name: str, box: tuple) -> list[int]:
    sample = figure_components.box(given.get(name))
    if sample is None or not figure_components.contains(box, sample):
        raise ProjectError(f"--design: figure component {name} must be a sample box inside its component")
    return list(sample)


def validated_components(given: object, element: dict, design: dict) -> list[dict]:
    if not isinstance(given, list):
        raise ProjectError("--design: figure components must be a list")
    measured = samples.part_boxes(element)
    claimed = {part for part, box in measured.items() if samples.primary_role(box, design)}
    found = {}
    for component in given:
        if not isinstance(component, dict) or component.get("role") not in figure_components.ROLES:
            raise ProjectError(_messages()["component_role"].format(roles=config.listed(figure_components.ROLES)))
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
            raise ProjectError(_messages()["component_keys"].format(role=role, keys=config.listed(sorted(keys))))
        box = figure_components.box(component.get("box"))
        if box is None or not figure_components.contains(element["box"], box):
            raise ProjectError(f"--design: figure component {role} box must lie inside its card: {component.get('box')} is not inside {list(element['box'])}")
        identity = component.get("id", f"{role}_{samples.part_key(element['box'], box)}")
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
            child.update(samples.text_role({key: component.get(key, base[key]) for key in samples.ROLE_KEYS}, tuple(element["box"]), role))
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
