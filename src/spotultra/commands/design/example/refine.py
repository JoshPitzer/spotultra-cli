import json

from .... import config, datafiles
from ....core.design import elements, shades
from ....core.design.framing import boxes as framing_boxes
from ....core.report import slots
from ....core.report.template import text_runs as template_text_runs
from ....errors import ProjectError
from . import choices, cutouts, staging


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["refine"]


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _options() -> dict:
    return config.data(*datafiles.HELP_COMMANDS_EXAMPLE)["options"]


def apply(
    record: dict, target: str, spec: dict, edit: str, value: str, canvas, modes: dict, registry: dict | None = None, authoring: dict | None = None
) -> list[str]:
    records, messages = _records(), _messages()
    targets, keys = records["stage"]["targets"], records["target"]
    size = canvas.size
    entry = record[targets][target]
    if edit == "palette":
        _palette(entry, spec, value, keys, messages)
        return [target]
    if edit == "design":
        if entry[keys["status"]] != staging.CAPTURED:
            raise ProjectError(config.data(*datafiles.MESSAGES_DESIGN)["example"]["choices"]["not_captured"])
        try:
            given = json.loads(value)
        except (TypeError, ValueError, RecursionError) as error:
            raise ProjectError(messages["design_json"].format(error=error)) from None
        if spec.get("design") == records["designs"]["navigation"] and isinstance(given, dict) and set(given) == set(records["navigation_states"].values()):
            entry[keys["design_samples"]] = _navigation_samples(entry, given, canvas)
        entry[keys["design"]] = choices.validate(entry, spec.get("design"), given, modes, registry, authoring)
        return [target]
    if edit == "names":
        named = _named(entry, spec, value)
        entry[keys["typography"]] = {
            label: style for label, style in entry.get(keys["typography"], {}).items() if named.get(label) == entry.get(keys["names"], {}).get(label)
        }
        entry[keys["names"]] = named
        return [target]
    if edit == "typography":
        entry[keys["typography"]] = _typography(entry, spec, value)
        return [target]
    _region_edit(record, targets, target, entry, keys, edit, value, size, messages)
    return [target]


def _palette(entry: dict, spec: dict, value: str, keys: dict, messages: dict) -> None:
    if not spec.get("marks") or entry[keys["status"]] != staging.CAPTURED:
        raise ProjectError(messages["palette_layer"])
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(messages["palette_json"].format(error=error)) from None
    if not isinstance(given, list) or any(not isinstance(colour, str) for colour in given):
        raise ProjectError(messages["palette_colours"])
    entry[keys["palette"]] = list(dict.fromkeys(shades.hex_colour(shades.parse_colour(colour)) for colour in given))


def _region_edit(record: dict, targets: str, target: str, entry: dict, keys: dict, edit: str, value: str, size, messages: dict) -> None:
    regions = [tuple(r) for r in entry.get(keys["regions"], [])]
    excludes = [tuple(r) for r in entry.get(keys["excludes"], [])]
    held = entry.get(keys["elements"], [])
    if edit == "box":
        regions, excludes = ([] if value.strip().lower() == staging.NONE else [framing_boxes.parse_box(value, size)]), []
    elif edit == "regions":
        regions, excludes = framing_boxes.parse_regions(value, size), []
    elif edit == "add":
        added = framing_boxes.parse_box(value, size)
        if added not in regions:
            regions.append(added)
    elif edit == "elements":
        if entry[keys["status"]] != staging.CAPTURED:
            raise ProjectError(messages["elements_status"].format(target=target, status=entry[keys["status"]]))
        held = _chosen_elements(regions, framing_boxes.parse_regions(value, size, _options()["elements"]))
    else:
        excludes.append(framing_boxes.parse_box(value, size))
    record[targets][target] = _layer_entry(regions, excludes, True, held, entry.get(keys["names"]))
    if keys["typography"] in entry and record[targets][target][keys["status"]] == staging.CAPTURED:
        record[targets][target][keys["typography"]] = entry[keys["typography"]]
    if keys["header_assets"] in entry:
        record[targets][target][keys["header_assets"]] = entry[keys["header_assets"]]
    if keys["design"] in entry and record[targets][target][keys["status"]] == staging.CAPTURED:
        record[targets][target][keys["design"]] = entry[keys["design"]]
        if keys["design_samples"] in entry:
            record[targets][target][keys["design_samples"]] = entry[keys["design_samples"]]


def _named(entry: dict, spec: dict, value: str) -> dict:
    records, messages = _records(), _messages()
    keys = records["target"]
    labels = spec.get("names", [])
    if not labels:
        raise ProjectError(messages["no_names"].format(layer=spec["layer"]))
    if entry[keys["status"]] != staging.CAPTURED:
        raise ProjectError(messages["names_status"].format(layer=spec["layer"], status=entry[keys["status"]]))
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(messages["names_json"].format(error=error)) from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(messages["names"].format(layer=spec["layer"], labels=config.listed(labels)))
    boxes = [element[records["element"]["box"]] for item in entry.get(keys["elements"], []) for element in item[records["element_group"]["items"]]]
    for label in labels:
        if given[label] is not None and given[label] not in boxes:
            raise ProjectError(messages["not_element"].format(label=label, box=given[label], layer=spec["layer"], boxes=config.listed(map(str, boxes))))
    chosen = [tuple(given[label]) for label in labels if given[label] is not None]
    if len(chosen) != len(set(chosen)):
        raise ProjectError(messages["one_name"])
    return {label: given[label] for label in labels}


def _typography(entry: dict, spec: dict, value: str) -> dict:
    keys, messages = _records()["target"], _messages()
    labels = [label for label in spec.get("text_runs", {}) if entry.get(keys["names"], {}).get(label) is not None]
    if entry[keys["status"]] != staging.CAPTURED or not labels:
        raise ProjectError(messages["typography_names"])
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(messages["typography_json"].format(error=error)) from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(messages["typography"].format(labels=config.listed(labels)))
    problems = [
        messages["typography_problem"].format(label=label, problem=problem)
        for label in labels
        for problem in template_text_runs.text_run_problems(given[label], require_typography=True)
    ]
    if problems:
        raise ProjectError(messages["typography_problems"].format(problems=config.listed(problems)))
    return {label: {"fontStyle": "normal", "textDecoration": "none", **style} for label, style in given.items()}


def _layer_entry(regions: list, excludes: list, chosen: bool, held: list, names: dict | None) -> dict:
    keys = _records()["target"]
    if not regions:
        return {keys["status"]: staging.ABSENT, keys["chosen"]: chosen, keys["at"]: config.now()}
    detail = {keys["regions"]: [list(r) for r in regions], keys["excludes"]: [list(r) for r in excludes], keys["chosen"]: chosen, keys["elements"]: held}
    return staging.captured(None, {**detail, **({keys["names"]: names} if names is not None else {})})


def _chosen_elements(regions: list, boxes: list) -> list[dict]:
    records = _records()
    group = records["element_group"]
    held: dict = {region: [] for region in regions}
    for box in boxes:
        home = next((region for region in regions if cutouts.within(box, region)), None)
        if home is None:
            inside = config.listed(str(list(region)) for region in regions)
            raise ProjectError(_messages()["outside_regions"].format(box=list(box), regions=inside))
        held[home].append(box)
    return [
        {group["region"]: list(region), group["chosen"]: True, group["items"]: [{records["element"]["box"]: list(box)} for box in slots.reading_order(found)]}
        for region, found in held.items()
    ]


def _navigation_samples(entry: dict, given: dict, canvas) -> list[dict]:
    records = _records()
    box_key, sample_keys = records["element"]["box"], records["design_sample"]
    boxes = framing_boxes.parse_regions(json.dumps([box for box in given.values() if box is not None]), canvas.size, _options()["design"])
    measured = {tuple(item[box_key]) for item in choices.candidates({**entry, records["target"]["design_samples"]: []})}
    samples = []
    for box in boxes:
        if box in measured:
            continue
        parent = next((item[box_key] for item in choices.elements(entry) if cutouts.within(box, item[box_key])), None)
        if parent is None:
            raise ProjectError(_messages()["navigation_sample"].format(box=list(box)))
        samples.append({sample_keys["box"]: list(box), sample_keys["parent"]: parent, **elements.look(canvas, box)})
    return samples
