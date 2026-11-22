import json

from .... import config
from ....core.design import elements, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.report import slots
from ....core.report.template import text_runs as template_text_runs
from ....errors import ProjectError
from . import choices, cutouts, staging

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["refine"]


def apply(
    record: dict, target: str, spec: dict, edit: str, value: str, canvas, modes: dict, registry: dict | None = None, authoring: dict | None = None
) -> list[str]:
    size = canvas.size
    entry = record["targets"][target]
    if edit == "palette":
        if not spec.get("marks") or entry["status"] != staging.CAPTURED:
            raise ProjectError("--palette requires a captured chart-area layer")
        try:
            given = json.loads(value)
        except (TypeError, ValueError, RecursionError) as error:
            raise ProjectError(f"--palette must be a JSON list of colours: {error}") from None
        if not isinstance(given, list) or any(not isinstance(colour, str) for colour in given):
            raise ProjectError("--palette must be a JSON list of #RRGGBB colours, in data-series order")
        entry["palette"] = list(dict.fromkeys(shades.hex_colour(shades.parse_colour(colour)) for colour in given))
        return [target]
    if edit == "design":
        if entry["status"] != staging.CAPTURED:
            raise ProjectError("--design requires a captured layer; set its regions and elements first")
        try:
            given = json.loads(value)
        except (TypeError, ValueError, RecursionError) as error:
            raise ProjectError(f"--design must be JSON: {error}") from None
        if spec.get("design") == "navigation" and isinstance(given, dict) and set(given) == {"normal", "selected"}:
            entry["design_samples"] = _navigation_samples(entry, given, canvas)
        entry["design"] = choices.validate(entry, spec.get("design"), given, modes, registry, authoring)
        return [target]
    if edit == "names":
        named = _named(entry, spec, value)
        entry["typography"] = {label: style for label, style in entry.get("typography", {}).items() if named.get(label) == entry.get("names", {}).get(label)}
        entry["names"] = named
        return [target]
    if edit == "typography":
        entry["typography"] = _typography(entry, spec, value)
        return [target]
    regions = [tuple(r) for r in entry.get("regions", [])]
    excludes = [tuple(r) for r in entry.get("excludes", [])]
    held = entry.get("elements", [])
    if edit == "box":
        regions, excludes = ([] if value.strip().lower() == staging.NONE else [framing_boxes.parse_box(value, size)]), []
    elif edit == "regions":
        regions, excludes = framing_boxes.parse_regions(value, size), []
    elif edit == "add":
        added = framing_boxes.parse_box(value, size)
        if added not in regions:
            regions.append(added)
    elif edit == "elements":
        if entry["status"] != staging.CAPTURED:
            raise ProjectError(f"{target} is {entry['status']}; set its regions before its elements")
        held = _chosen_elements(regions, framing_boxes.parse_regions(value, size, "--elements"))
    else:
        excludes.append(framing_boxes.parse_box(value, size))
    record["targets"][target] = _layer_entry(regions, excludes, True, held, entry.get("names"))
    if "typography" in entry and record["targets"][target]["status"] == staging.CAPTURED:
        record["targets"][target]["typography"] = entry["typography"]
    if "header_assets" in entry:
        record["targets"][target]["header_assets"] = entry["header_assets"]
    if "design" in entry and record["targets"][target]["status"] == staging.CAPTURED:
        record["targets"][target]["design"] = entry["design"]
        if "design_samples" in entry:
            record["targets"][target]["design_samples"] = entry["design_samples"]
    return [target]


def _named(entry: dict, spec: dict, value: str) -> dict:
    labels = spec.get("names", [])
    if not labels:
        raise ProjectError(f"--names: the {spec['layer']} layer takes no names")
    if entry["status"] != staging.CAPTURED:
        raise ProjectError(f"--names: the {spec['layer']} layer is {entry['status']}; set its regions before naming its elements")
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"--names must be a JSON object: {error}") from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(_messages()["names"].format(layer=spec["layer"], labels=config.listed(labels)))
    boxes = [element["box"] for item in entry.get("elements", []) for element in item["items"]]
    for label in labels:
        if given[label] is not None and given[label] not in boxes:
            raise ProjectError(
                f"--names: {label} {given[label]} is not one of the {spec['layer']} layer's elements {boxes}; correct them with --elements first"
            )
    chosen = [tuple(given[label]) for label in labels if given[label] is not None]
    if len(chosen) != len(set(chosen)):
        raise ProjectError("--names: one element takes one name")
    return {label: given[label] for label in labels}


def _typography(entry: dict, spec: dict, value: str) -> dict:
    labels = [label for label in spec.get("text_runs", {}) if entry.get("names", {}).get(label) is not None]
    if entry["status"] != staging.CAPTURED or not labels:
        raise ProjectError("--typography requires captured, named text elements; set --names first")
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"--typography must be a JSON object: {error}") from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(_messages()["typography"].format(labels=config.listed(labels)))
    problems = [f"`{label}{problem}" for label in labels for problem in template_text_runs.text_run_problems(given[label], require_typography=True)]
    if problems:
        raise ProjectError(_messages()["typography_problems"].format(problems=config.listed(problems)))
    return {label: {"fontStyle": "normal", "textDecoration": "none", **style} for label, style in given.items()}


def _layer_entry(regions: list, excludes: list, chosen: bool, held: list, names: dict | None) -> dict:
    if not regions:
        return {"status": staging.ABSENT, "chosen": chosen, "at": staging.now()}
    detail = {"regions": [list(r) for r in regions], "excludes": [list(r) for r in excludes], "chosen": chosen, "elements": held}
    return staging.captured(None, {**detail, **({"names": names} if names is not None else {})})


def _chosen_elements(regions: list, boxes: list) -> list[dict]:
    held: dict = {region: [] for region in regions}
    for box in boxes:
        home = next((region for region in regions if cutouts.within(box, region)), None)
        if home is None:
            inside = [list(region) for region in regions]
            raise ProjectError(f"--elements: {list(box)} lies outside this layer's regions {inside}; an element sits inside one region")
        held[home].append(box)
    return [{"region": list(region), "chosen": True, "items": [{"box": list(box)} for box in slots.reading_order(found)]} for region, found in held.items()]


def _navigation_samples(entry: dict, given: dict, canvas) -> list[dict]:
    boxes = framing_boxes.parse_regions(json.dumps([box for box in given.values() if box is not None]), canvas.size, "--design")
    measured = {tuple(item["box"]) for item in choices.candidates({**entry, "design_samples": []})}
    samples = []
    for box in boxes:
        if box in measured:
            continue
        parent = next((item["box"] for item in choices.elements(entry) if cutouts.within(box, item["box"])), None)
        if parent is None:
            raise ProjectError(f"--design: navigation sample {list(box)} must lie within a current navigation element; use measure to check its bounds")
        samples.append({"box": list(box), "parent": parent, **elements.look(canvas, box)})
    return samples
