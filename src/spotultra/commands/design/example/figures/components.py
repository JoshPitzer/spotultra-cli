from ..... import config, datafiles
from .....core.report import controls, figure_components
from .....core.report.layout import bounds
from .....errors import ProjectError
from . import samples


def _component_sample(given: dict, name: str, box: tuple) -> list[int]:
    sample = bounds(given.get(name))
    if sample is None or not figure_components.contains(box, sample):
        raise ProjectError(samples.messages()["component_sample"].format(name=name))
    return list(sample)


def validated_components(given: object, element: dict, design: dict) -> list[dict]:
    record, texts, values = samples.records(), samples.messages(), config.data(*datafiles.REPORT_FIGURES)
    child_keys, role_keys, card_keys, card_box = record["figure_component"], record["figure_role"], record["figure_design"], record["element"]["box"]
    roles = values["roles"]
    filled = tuple(roles[name] for name in values["filled_roles"])
    if not isinstance(given, list):
        raise ProjectError(texts["components_list"])
    measured = samples.part_boxes(element)
    claimed = {part for part, box in measured.items() if samples.primary_role(box, design)}
    found = {}
    for component in given:
        if not isinstance(component, dict) or component.get(child_keys["role"]) not in figure_components.ROLES:
            raise ProjectError(texts["component_role"].format(roles=config.listed(figure_components.ROLES)))
        role = component[child_keys["role"]]
        _require_component_keys(component, role, child_keys, role_keys, roles, filled, texts)
        box = bounds(component.get(child_keys["box"]))
        if box is None or not figure_components.contains(element[card_box], box):
            raise ProjectError(texts["component_box"].format(role=role, box=component.get(child_keys["box"]), card=list(element[card_box])))
        identity = component.get(child_keys["id"], record["figure_ids"]["component"].format(role=role, key=samples.part_key(element[card_box], box)))
        if not isinstance(identity, str) or not controls.IDENTIFIER.fullmatch(identity) or identity in found:
            raise ProjectError(texts["component_id"])
        parts = component.get(child_keys["parts"])
        if not isinstance(parts, list) or any(not isinstance(part, str) or part not in measured for part in parts):
            raise ProjectError(texts["component_parts"].format(identity=identity))
        for part in parts:
            if part in claimed or not figure_components.contains(box, measured[part]):
                raise ProjectError(texts["part_assigned"].format(part=part, identity=identity))
            claimed.add(part)
        child = _component_child(component, role, box, parts, identity, element, design, child_keys, card_keys, card_box, roles, texts)
        found[identity] = child
    return list(found.values())


def _require_component_keys(component, role, child_keys, role_keys, roles, filled, texts) -> None:
    keys = {child_keys["role"], child_keys["box"], child_keys["parts"], child_keys["id"]}
    if role in figure_components.TEXT_ROLES:
        keys.update((role_keys["alignment"], role_keys["typography"], child_keys["ink"]))
    if role in filled:
        keys.add(child_keys["fill"])
    if role == roles["status"]:
        keys.add(child_keys["radius"])
    if role == roles["progress"]:
        keys.add(child_keys["track"])
    if role == roles["unsupported"]:
        keys.add(child_keys["reason"])
    if set(component) - keys:
        raise ProjectError(texts["component_keys"].format(role=role, keys=config.listed(sorted(keys))))


def _component_child(component, role, box, parts, identity, element, design, child_keys, card_keys, card_box, roles, texts) -> dict:
    child = {child_keys["role"]: role, child_keys["box"]: list(box), child_keys["parts"]: list(parts), child_keys["id"]: identity}
    if role in figure_components.TEXT_ROLES:
        base = design[card_keys["value"]] if role == roles["comparison_value"] else design[card_keys["label"]] or design[card_keys["value"]]
        child.update(samples.text_role({key: component.get(key, base[key]) for key in samples.ROLE_KEYS}, tuple(element[card_box]), role))
        if child_keys["ink"] in component:
            child[child_keys["ink"]] = _component_sample(component, child_keys["ink"], box)
    if child_keys["fill"] in component or role == roles["progress"]:
        child[child_keys["fill"]] = _component_sample(component, child_keys["fill"], box)
    if role == roles["progress"]:
        child[child_keys["track"]] = _component_sample(component, child_keys["track"], box)
    if role == roles["status"]:
        radius = component.get(child_keys["radius"], 0)
        if type(radius) is not int or not 0 <= radius <= min(box[2] - box[0], box[3] - box[1]) // 2:
            raise ProjectError(texts["status_radius"])
        child[child_keys["radius"]] = radius
    if role == roles["unsupported"]:
        reason = component.get(child_keys["reason"])
        if not isinstance(reason, str) or not reason.strip():
            raise ProjectError(texts["unsupported_reason"])
        child[child_keys["reason"]] = reason.strip()
    return child
