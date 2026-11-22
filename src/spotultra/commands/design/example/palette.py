from .... import config
from ....core.design import constants, shades
from . import choices, staging

RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def measured(found: list[dict]) -> list[str]:
    records = _records()
    box, marks, mark = records["element"]["box"], records["element"]["marks"], records["mark"]
    weighed = sorted(
        (
            (mark_entry[mark["share"]] * (element[box][2] - element[box][0]) * (element[box][3] - element[box][1]), mark_entry[mark["colour"]])
            for element in found
            for mark_entry in element.get(marks, [])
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
    records = _records()
    targets, keys, result, sources = records["stage"]["targets"], records["target"], records["palette"], records["palette_sources"]
    charts = [record[targets][name] for name, spec in specs.items() if spec.get("marks") and record[targets][name][keys["status"]] == staging.CAPTURED]
    chosen = next((entry[keys["palette"]] for entry in charts if keys["palette"] in entry), None)
    found = measured([element for entry in charts for element in choices.elements(entry)])
    return {result["value"]: chosen if chosen is not None else found, result["source"]: sources["chosen"] if chosen is not None else sources["measured"]}


def _close(first: str, second: str) -> bool:
    return shades.colour_distance(shades.parse_colour(first), shades.parse_colour(second)) <= constants.CONTENT_TOLERANCE
