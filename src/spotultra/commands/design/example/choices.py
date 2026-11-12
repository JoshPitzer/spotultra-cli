from ....core.design import constants, shades
from ....errors import ProjectError
from . import navigation as staged_navigation
from .controls import design as control_design
from .figures import design as figure_design
from .headers import design as header_design
from .slicers import design as slicer_design
from .visuals import design as visual_design


def elements(entry: dict) -> list[dict]:
    return [element for region in entry.get("elements", []) for element in region["items"]]


def candidates(entry: dict) -> list[dict]:
    found = {}
    measured = elements(entry)
    parents = {tuple(element["box"]) for element in measured}
    for element in measured:
        for item in (element, *element.get("parts", [])):
            found.setdefault(tuple(item["box"]), item)
    for sample in entry.get("design_samples", []):
        if not isinstance(sample, dict):
            continue
        box, parent = _box(sample.get("box")), _box(sample.get("parent"))
        if box is None or parent not in parents:
            continue
        if parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]:
            found.setdefault(box, sample)
    return list(found.values())


def validate(entry: dict, kind: str, given: object, modes: dict, registry: dict | None = None, authoring: dict | None = None) -> dict | list:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured layer; set its regions and elements first")
    if kind == "navigation":
        return staged_navigation.validate(entry, given) if staged_navigation.detailed(given) else _navigation_choice(entry, given)
    if kind == "slicer":
        return slicer_design.validate(entry, given, modes)
    if kind == "header":
        return header_design.validate(entry, given)
    if kind == "visual":
        return visual_design.validate(entry, given, registry, authoring)
    if kind == "figure":
        return figure_design.validate(entry, given)
    if kind == "control":
        return control_design.validate(entry, given)
    raise ProjectError(f"--design: the {kind} layer takes no design choices")


def _box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(isinstance(number, bool) or not isinstance(number, int) for number in value):
        return None
    return tuple(value)


def _navigation_choice(entry: dict, given: object) -> dict:
    if not isinstance(given, dict) or set(given) != {"normal", "selected"}:
        raise ProjectError("--design for navigation states normal and selected, each a measured element or part box, or null when unobserved")
    boxes = {tuple(item["box"]) for item in candidates(entry)}
    chosen = {}
    for state in ("normal", "selected"):
        box = given[state]
        if box is not None and (_box(box) is None or tuple(box) not in boxes):
            raise ProjectError(f"--design: navigation {state} must name a measured element or part box, or null when unobserved")
        chosen[state] = list(box) if box is not None else None
    if chosen["normal"] is not None and chosen["normal"] == chosen["selected"]:
        raise ProjectError("--design: one navigation candidate cannot represent both normal and selected states")
    return chosen


def navigation(entry: dict) -> dict:
    if staged_navigation.detailed(entry["design"]):
        return {"items": staged_navigation.compiled(entry["design"])}
    found = {tuple(item["box"]): item for item in candidates(entry)}
    return {state: _look(found[tuple(box)]) if box is not None else None for state, box in entry["design"].items()}


def navigation_samples(entry: dict) -> list[list[int]]:
    if staged_navigation.detailed(entry["design"]):
        return []
    return [list(box) for box in entry["design"].values() if box is not None]


def _look(item: dict) -> dict:
    return {
        "fill": item["fill"],
        "plain": shades.colour_distance(shades.parse_colour(item["fill"]), shades.parse_colour(item["around"])) <= constants.BLOCK_TOLERANCE,
        "ink": item.get("ink"),
        "outline": item.get("outline"),
    }


def _close(first: str | None, second: str | None) -> bool:
    return (
        first == second
        if first is None or second is None
        else shades.colour_distance(shades.parse_colour(first), shades.parse_colour(second)) <= constants.CONTENT_TOLERANCE
    )


def suggest(entry: dict, kind: str, modes: dict, registry: dict | None = None) -> dict:
    if kind == "navigation":
        return _suggest_navigation(entry)
    if kind == "slicer":
        return slicer_design.suggest(entry, modes)
    if kind == "header":
        return header_design.suggest(entry)
    if kind == "visual":
        return visual_design.suggest(entry, registry)
    if kind == "figure":
        return figure_design.suggest(entry)
    if kind == "control":
        return control_design.suggest(entry)
    raise ProjectError(f"--design: the {kind} layer takes no design choices")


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
    measured = elements(entry)
    found = measured[0].get("parts", []) if len(measured) == 1 and len(measured[0].get("parts", [])) > 1 else measured
    value = {"normal": None, "selected": None}
    if found:
        grouped = _groups(found, "fill")
        if len(grouped) == 1:
            grouped = _groups(found, "ink")
        if len(grouped) == 1 and len(found) > 1:
            value["normal"] = list(grouped[0][0]["box"])
        elif len(grouped) == 2 and len(grouped[1]) == 1 < len(grouped[0]):
            value = {"normal": list(grouped[0][0]["box"]), "selected": list(grouped[1][0]["box"])}
    return {
        "value": value,
        "item_design": staged_navigation.proposal(entry, value),
        "state_views": list(entry.get("navigation_files", {}).keys()),
        "candidates": candidates(entry),
        "uncertainties": ["navigation_states", "unobserved_states"],
    }
