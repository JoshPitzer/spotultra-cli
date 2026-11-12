import hashlib
from pathlib import Path

from ....core import visual_vocabulary
from ....core.catalog import examples as catalog_examples
from ....core.design import constants
from ....errors import ProjectError
from . import choices, layout, navigation, palette, readiness, staging, transaction
from .headers import styles as header_styles


def arrangement(root: Path, example: str) -> dict:
    entry = staging.entry(root, example)
    stage = catalog_examples.example_stage(root, entry["example"])
    with staging.lock(root, entry["example"]):
        return _arrangement(root, entry, stage)


def _arrangement(root: Path, entry: dict, stage: Path) -> dict:
    record = staging.manifest(stage)
    if transaction.pending(stage) or not record.get(staging.REVIEWED):
        raise ProjectError(f"example {entry['example']} is not staged and reviewed; `spotultra example {entry['example']}` gives its next step")
    left, top, right, bottom = record["targets"]["canvas-content"]["box"]
    specs = staging.targets()
    placed = {name: record["targets"][name] for name, spec in specs.items() if spec.get("slot") and record["targets"][name]["status"] == staging.CAPTURED}
    unmeasured = [name for name, target in placed.items() if not target.get("elements")]
    if unmeasured:
        raise ProjectError(
            f"example {entry['example']} records no elements for {', '.join(unmeasured)}; run `spotultra example {entry['example']} render`, "
            "check each layer's elements against its image and review again"
        )
    unnamed = readiness.unnamed(record, specs)
    if unnamed:
        raise ProjectError(
            f"example {entry['example']} has not named the elements of {'; '.join(unnamed)}; `spotultra example {entry['example']}` gives its next step"
        )
    untyped = readiness.untyped(record, specs)
    if untyped:
        raise ProjectError(
            f"example {entry['example']} has no reviewed typography for {'; '.join(untyped)}; record it with `layers --layer <layer> --typography '<JSON>'`"
        )
    context = visual_vocabulary.read(root)
    undecided = readiness.undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(
            f"example {entry['example']} has no reviewed design choices for {', '.join(undecided)}; record them with `layers --layer <layer> --design '<JSON>'`"
        )
    layout_problems = readiness.text_layout_problems(stage, record, specs)
    if layout_problems:
        raise ProjectError(
            f"example {entry['example']} has no current staged text layout: {'; '.join(layout_problems)}; "
            f"run `spotultra example {entry['example']} render`, inspect its text layout and review again"
        )
    held = {name: [element for item in target["elements"] for element in item["items"]] for name, target in placed.items()}
    roles = {name: {tuple(box): label for label, box in target.get("names", {}).items() if box} for name, target in placed.items()}
    regions: dict[str, list] = {}
    for name, target in placed.items():
        for item in target["elements"]:
            for element in item["items"]:
                box = tuple(element["box"])
                role = roles[name].get(box)
                placed_box = layout.placed(record["text_layout"]["rooms"][name][role], layout.alignment(target, role)) if role else box
                held_regions = regions.setdefault(role or specs[name]["slot"], [])
                if placed_box not in held_regions:
                    held_regions.append(placed_box)
    text_runs = {
        run: {**placed[name]["typography"][label], **({"color": element["ink"]} if element.get("ink") else {})}
        for name, found in held.items()
        for element in found
        for label, run in specs[name].get("text_runs", {}).items()
        if roles[name].get(tuple(element["box"])) == label
    }
    nav_entry = next((target for key, target in placed.items() if specs[key].get("design") == "navigation"), {})
    nav_design = nav_entry.get("design")
    if navigation.detailed(nav_design):
        regions["navigation"] = [tuple(item["box"]) for item in nav_design["items"]]
    background = constants.BACKGROUND_FILE if record["targets"]["canvas-background"].get("kind") == "image" else None
    asset_names = [name for key, target in placed.items() if specs[key].get("design") == "header" for name in target.get("header_assets", {})]
    if navigation.detailed(nav_design) and nav_design["surface"]:
        background = navigation.NEUTRAL
        asset_names.append(navigation.MARKER)
    if background:
        asset_names.append(background)
    try:
        assets = {name: staging.staged_asset(stage, name).read_bytes() for name in asset_names}
    except OSError as error:
        raise ProjectError(f"could not read reviewed example assets: {error}") from None
    return {
        "example": entry["example"],
        "example_source": {
            "example": entry["example"],
            "raw_sha256": entry["sha256"],
            "stage_sha256": hashlib.sha256((stage / staging.STAGE_FILE).read_bytes()).hexdigest(),
        },
        "size": (right - left, bottom - top),
        "colour": record["targets"]["canvas-background"].get("colour"),
        "background": background,
        "assets": assets,
        "logo_assets": [name for key, target in placed.items() if specs[key].get("design") == "header" for name in header_styles.logo_assets(target)],
        "regions": regions,
        "slicers": [style for name, target in placed.items() if specs[name].get("design") == "slicer" for style in target["slicer_styles"]],
        "visuals": [style for name, target in placed.items() if specs[name].get("design") == "visual" for style in target["visual_styles"]],
        "figures": [style for name, target in placed.items() if specs[name].get("design") == "figure" for style in target["figure_styles"]],
        "headers": [item for name, target in placed.items() if specs[name].get("design") == "header" for item in target.get("header_visuals", [])],
        "controls": [item for name, target in placed.items() if specs[name].get("design") == "control" for item in target["control_visuals"]],
        "navigation": next((choices.navigation(placed[name]) for name in placed if specs[name].get("design") == "navigation"), None),
        "navigation_samples": next((choices.navigation_samples(placed[name]) for name in placed if specs[name].get("design") == "navigation"), []),
        "text_runs": text_runs,
        "palette": palette.chosen(record, specs)["value"],
    }
