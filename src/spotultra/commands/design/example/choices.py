from .... import config
from ....core.design import constants, shades
from ....errors import ProjectError
from . import navigation as staged_navigation
from .controls import design as control_design
from .figures import design as figure_design
from .headers import design as header_design
from .slicers import design as slicer_design
from .visuals import design as visual_design

EXAMPLE_DIR = "example"
RECORDS_FILE = "records.yaml"
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _records() -> dict:
    return config.data(EXAMPLE_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["choices"]


def elements(entry: dict) -> list[dict]:
    records = _records()
    return [element for region in entry.get(records["target"]["elements"], []) for element in region[records["element_group"]["items"]]]


def candidates(entry: dict) -> list[dict]:
    records = _records()
    box_key, parts_key, sample_keys = records["element"]["box"], records["element"]["parts"], records["design_sample"]
    found = {}
    measured = elements(entry)
    parents = {tuple(element[box_key]) for element in measured}
    for element in measured:
        for item in (element, *element.get(parts_key, [])):
            found.setdefault(tuple(item[box_key]), item)
    for sample in entry.get(records["target"]["design_samples"], []):
        if not isinstance(sample, dict):
            continue
        box, parent = _box(sample.get(sample_keys["box"])), _box(sample.get(sample_keys["parent"]))
        if box is None or parent not in parents:
            continue
        if parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]:
            found.setdefault(box, sample)
    return list(found.values())


def validate(entry: dict, kind: str, given: object, modes: dict, registry: dict | None = None, authoring: dict | None = None) -> dict | list:
    records, messages = _records(), _messages()
    designs = records["designs"]
    if entry.get(records["target"]["status"]) != records["statuses"]["captured"]:
        raise ProjectError(messages["not_captured"])
    if kind == designs["navigation"]:
        return staged_navigation.validate(entry, given) if staged_navigation.detailed(given) else _navigation_choice(entry, given)
    if kind == designs["slicer"]:
        return slicer_design.validate(entry, given, modes)
    if kind == designs["header"]:
        return header_design.validate(entry, given)
    if kind == designs["visual"]:
        return visual_design.validate(entry, given, registry, authoring)
    if kind == designs["figure"]:
        return figure_design.validate(entry, given)
    if kind == designs["control"]:
        return control_design.validate(entry, given)
    raise ProjectError(messages["no_design"].format(kind=kind))


def _box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(isinstance(number, bool) or not isinstance(number, int) for number in value):
        return None
    return tuple(value)


def _navigation_choice(entry: dict, given: object) -> dict:
    records, messages = _records(), _messages()
    states = records["navigation_states"]
    if not isinstance(given, dict) or set(given) != set(states.values()):
        raise ProjectError(messages["navigation_states"])
    boxes = {tuple(item[records["element"]["box"]]) for item in candidates(entry)}
    chosen = {}
    for state in states.values():
        box = given[state]
        if box is not None and (_box(box) is None or tuple(box) not in boxes):
            raise ProjectError(messages["navigation_state"].format(state=state))
        chosen[state] = list(box) if box is not None else None
    if chosen[states["normal"]] is not None and chosen[states["normal"]] == chosen[states["selected"]]:
        raise ProjectError(messages["same_state"])
    return chosen


def navigation(entry: dict) -> dict:
    records = _records()
    design = entry[records["target"]["design"]]
    if staged_navigation.detailed(design):
        return {"items": staged_navigation.compiled(design)}
    found = {tuple(item[records["element"]["box"]]): item for item in candidates(entry)}
    return {state: _look(found[tuple(box)]) if box is not None else None for state, box in design.items()}


def navigation_samples(entry: dict) -> list[list[int]]:
    design = entry[_records()["target"]["design"]]
    if staged_navigation.detailed(design):
        return []
    return [list(box) for box in design.values() if box is not None]


def _look(item: dict) -> dict:
    keys = _records()["element"]
    return {
        "fill": item[keys["fill"]],
        "plain": shades.colour_distance(shades.parse_colour(item[keys["fill"]]), shades.parse_colour(item[keys["around"]])) <= constants.BLOCK_TOLERANCE,
        "ink": item.get(keys["ink"]),
        "outline": item.get(keys["outline"]),
    }


def _close(first: str | None, second: str | None) -> bool:
    return (
        first == second
        if first is None or second is None
        else shades.colour_distance(shades.parse_colour(first), shades.parse_colour(second)) <= constants.CONTENT_TOLERANCE
    )


def suggest(entry: dict, kind: str, modes: dict, registry: dict | None = None) -> dict:
    designs = _records()["designs"]
    if kind == designs["navigation"]:
        return _suggest_navigation(entry)
    if kind == designs["slicer"]:
        return slicer_design.suggest(entry, modes)
    if kind == designs["header"]:
        return header_design.suggest(entry)
    if kind == designs["visual"]:
        return visual_design.suggest(entry, registry)
    if kind == designs["figure"]:
        return figure_design.suggest(entry)
    if kind == designs["control"]:
        return control_design.suggest(entry)
    raise ProjectError(_messages()["no_design"].format(kind=kind))


def _groups(found: list[dict], key: str) -> list[list[dict]]:
    groups = []
    for item in found:
        home = next((group for group in groups if _close(item.get(key), group[0].get(key))), None)
        if home is None:
            groups.append([item])
        else:
            home.append(item)
    return sorted(groups, key=len, reverse=True)


def _suggest_navigation(entry: dict) -> dict:
    records = _records()
    states, choice = records["navigation_states"], records["design_choice"]
    box_key, parts_key = records["element"]["box"], records["element"]["parts"]
    measured = elements(entry)
    found = measured[0].get(parts_key, []) if len(measured) == 1 and len(measured[0].get(parts_key, [])) > 1 else measured
    value = {states["normal"]: None, states["selected"]: None}
    if found:
        grouped = _groups(found, records["element"]["fill"])
        if len(grouped) == 1:
            grouped = _groups(found, records["element"]["ink"])
        if len(grouped) == 1 and len(found) > 1:
            value[states["normal"]] = list(grouped[0][0][box_key])
        elif len(grouped) == 2 and len(grouped[1]) == 1 < len(grouped[0]):
            value = {states["normal"]: list(grouped[0][0][box_key]), states["selected"]: list(grouped[1][0][box_key])}
    return {
        choice["value"]: value,
        choice["item_design"]: staged_navigation.proposal(entry, value),
        choice["state_views"]: list(entry.get(records["target"]["navigation_files"], {}).keys()),
        choice["candidates"]: candidates(entry),
        choice["uncertainties"]: ["navigation_states", "unobserved_states"],
    }
