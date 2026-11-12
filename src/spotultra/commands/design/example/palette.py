from ....core.design import constants, shades
from . import choices, staging


def measured(found: list[dict]) -> list[str]:
    weighed = sorted(
        (
            (mark["share"] * (element["box"][2] - element["box"][0]) * (element["box"][3] - element["box"][1]), mark["colour"])
            for element in found
            for mark in element.get("marks", [])
        ),
        reverse=True,
    )
    kept: list[list] = []
    for weight, colour in weighed:
        home = next((entry for entry in kept if _close(entry[1], colour)), None)
        if home is None:
            kept.append([weight, colour])
        else:
            home[0] += weight
    return [colour for _, colour in sorted(kept, key=lambda entry: entry[0], reverse=True)]


def chosen(record: dict, specs: dict) -> dict:
    charts = [record["targets"][name] for name, spec in specs.items() if spec.get("marks") and record["targets"][name]["status"] == staging.CAPTURED]
    chosen = next((entry["palette"] for entry in charts if "palette" in entry), None)
    found = measured([element for entry in charts for element in choices.elements(entry)])
    return {"value": chosen if chosen is not None else found, "source": "chosen" if chosen is not None else "measured"}


def _close(first: str, second: str) -> bool:
    return shades.colour_distance(shades.parse_colour(first), shades.parse_colour(second)) <= constants.CONTENT_TOLERANCE
