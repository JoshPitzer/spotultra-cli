import hashlib
from pathlib import Path

from .... import config, datafiles
from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.design import constants
from ....errors import ProjectError
from . import choices, layout, navigation, palette, readiness, staging, transaction
from .headers import styles as header_styles


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["arrangement"]


def _pbir() -> dict:
    return config.data(*datafiles.FORMATS_PBIR)


def _exchange() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)


def arrangement(root: Path, example: str) -> dict:
    entry = staging.entry(root, example)
    example_key = _exchange()["example_manifest"]["example"]
    stage = catalog_examples.example_stage(root, entry[example_key])
    with staging.lock(root, entry[example_key]):
        return _arrangement(root, entry, stage)


def _arrangement(root: Path, entry: dict, stage: Path) -> dict:
    records, messages, exchange = _records(), _messages(), _exchange()
    keys, element_box, designs = records["target"], records["element"]["box"], records["designs"]
    manifest, source = exchange["example_manifest"], exchange["example_source"]
    example = entry[manifest["example"]]
    record = staging.manifest(stage)
    targets, left, top, right, bottom, specs, placed = _reviewed(root, stage, record, records, keys, messages, example)
    regions, text_runs = _regions(records, record, keys, element_box, placed, specs)
    background, assets = _assets(records, keys, designs, placed, specs, targets, regions, stage, messages)
    return {
        "example": example,
        "example_source": {
            source["example"]: example,
            source["raw_sha256"]: entry[manifest["sha256"]],
            source["stage_sha256"]: hashlib.sha256((stage / staging.STAGE_FILE).read_bytes()).hexdigest(),
        },
        "size": (right - left, bottom - top),
        "colour": targets[constants.BACKGROUND_TARGET].get(keys["colour"]),
        "background": background,
        "assets": assets,
        "logo_assets": [name for key, target in placed.items() if specs[key].get("design") == designs["header"] for name in header_styles.logo_assets(target)],
        "regions": regions,
        "slicers": [style for name, target in placed.items() if specs[name].get("design") == designs["slicer"] for style in target[keys["slicer_styles"]]],
        "visuals": [style for name, target in placed.items() if specs[name].get("design") == designs["visual"] for style in target[keys["visual_styles"]]],
        "figures": [style for name, target in placed.items() if specs[name].get("design") == designs["figure"] for style in target[keys["figure_styles"]]],
        "headers": [
            item for name, target in placed.items() if specs[name].get("design") == designs["header"] for item in target.get(keys["header_visuals"], [])
        ],
        "controls": [item for name, target in placed.items() if specs[name].get("design") == designs["control"] for item in target[keys["control_visuals"]]],
        "navigation": next((choices.navigation(placed[name]) for name in placed if specs[name].get("design") == designs["navigation"]), None),
        "navigation_samples": next((choices.navigation_samples(placed[name]) for name in placed if specs[name].get("design") == designs["navigation"]), []),
        "text_runs": text_runs,
        "palette": palette.chosen(record, specs)[records["palette"]["value"]],
    }


def _reviewed(root, stage, record, records, keys, messages, example) -> tuple:
    if transaction.pending(stage) or not record.get(staging.REVIEWED):
        raise ProjectError(messages["not_reviewed"].format(example=example))
    targets = record[records["stage"]["targets"]]
    left, top, right, bottom = targets[constants.CANVAS_TARGET][keys["box"]]
    specs = staging.targets()
    placed = {name: targets[name] for name, spec in specs.items() if spec.get("slot") and targets[name][keys["status"]] == staging.CAPTURED}
    unmeasured = [name for name, target in placed.items() if not target.get(keys["elements"])]
    if unmeasured:
        raise ProjectError(messages["unmeasured"].format(example=example, layers=config.listed(unmeasured)))
    unnamed = readiness.unnamed(record, specs)
    if unnamed:
        raise ProjectError(messages["unnamed"].format(example=example, layers=config.listed(unnamed)))
    untyped = readiness.untyped(record, specs)
    if untyped:
        raise ProjectError(messages["untyped"].format(example=example, layers=config.listed(untyped)))
    context = visual_vocabulary.read(root)
    undecided = readiness.undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(messages["undecided"].format(example=example, layers=config.listed(undecided)))
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    if layout_problems:
        raise ProjectError(messages["text_layout"].format(example=example, problems=config.listed(layout_problems)))
    return targets, left, top, right, bottom, specs, placed


def _regions(records, record, keys, element_box, placed, specs) -> tuple:
    items = records["element_group"]["items"]
    held = {name: [element for item in target[keys["elements"]] for element in item[items]] for name, target in placed.items()}
    roles = {name: {tuple(box): label for label, box in target.get(keys["names"], {}).items() if box} for name, target in placed.items()}
    rooms = records["text_layout"]["rooms"]
    regions: dict[str, list] = {}
    for name, target in placed.items():
        for item in target[keys["elements"]]:
            for element in item[items]:
                box = tuple(element[element_box])
                role = roles[name].get(box)
                placed_box = layout.placed(record[records["stage"]["text_layout"]][rooms][name][role], layout.alignment(target, role)) if role else box
                held_regions = regions.setdefault(role or specs[name]["slot"], [])
                if placed_box not in held_regions:
                    held_regions.append(placed_box)
    color, ink = _pbir()["text_style"]["color"], records["element"]["ink"]
    text_runs = {
        run: {**placed[name][keys["typography"]][label], **({color: element[ink]} if element.get(ink) else {})}
        for name, found in held.items()
        for element in found
        for label, run in specs[name].get("text_runs", {}).items()
        if roles[name].get(tuple(element[element_box])) == label
    }
    return regions, text_runs


def _assets(records, keys, designs, placed, specs, targets, regions, stage, messages) -> tuple:
    nav_keys = records["navigation_design"]
    nav_entry = next((target for key, target in placed.items() if specs[key].get("design") == designs["navigation"]), {})
    nav_design = nav_entry.get(keys["design"])
    if navigation.detailed(nav_design):
        regions[designs["navigation"]] = [tuple(item[records["navigation_item"]["box"]]) for item in nav_design[nav_keys["items"]]]
    background = (
        constants.BACKGROUND_FILE if targets[constants.BACKGROUND_TARGET].get(keys["kind"]) == constants.constants_data()["margins"]["kinds"]["image"] else None
    )
    asset_names = [name for key, target in placed.items() if specs[key].get("design") == designs["header"] for name in target.get(keys["header_assets"], {})]
    if navigation.detailed(nav_design) and nav_design[nav_keys["surface"]]:
        background = records["stage_files"]["navigation"]["neutral"]
        asset_names.append(records["stage_files"]["navigation"]["marker"])
    if background:
        asset_names.append(background)
    try:
        assets = {name: staging.staged_asset(stage, name).read_bytes() for name in asset_names}
    except OSError as error:
        raise ProjectError(messages["assets"].format(error=error)) from None
    return background, assets
