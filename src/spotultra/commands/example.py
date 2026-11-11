import hashlib
import json
import shlex
from datetime import datetime, timezone
from io import BytesIO
from itertools import combinations, pairwise
from pathlib import Path

import yaml
from PIL import Image

from .. import config
from ..core import catalog, storage, visual_vocabulary
from ..core.design import constants, elements, framing, margins, measure, rendering, shades
from ..core.report import controls as report_controls
from ..core.report import slots
from ..core.report import theme as report_theme
from ..errors import ProjectError
from . import example_choices, example_controls, example_figures, example_headers, example_layout, example_navigation, example_slicers, example_visuals

TEXT_DIR = "example"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
TARGETS_FILE = "targets.yaml"
OUTPUT_FILE = "output.yaml"
DESIGN_FILE = "design.yaml"
STAGE_FILE = "stage.json"
GENERATION_FILE = "generation.json"
ACTIONS = ("canvas", "background", "layers", "render", "review", "measure")
LOOK_DIR = "_look"
REVIEWED = "reviewed_utc"
NONE = "none"
PENDING, CAPTURED, ABSENT = "pending", "captured", "absent"
ROLE_OVERLAP_SHARE = 0.25
ROLE_OVERLAP_INSET = 0.03
CHILD_EXCLUDES = {"controls": "control_excludes", "slicers": "slicer_excludes", "figures": "figure_excludes", "navigation": "navigation_excludes"}


def _guidance() -> dict:
    return yaml.safe_load((config.data_root() / TEXT_DIR / DESIGN_FILE).read_text())


def brief(result: object, action: str | None, layer: str | None = None) -> object:
    if not isinstance(result, dict) or action in (None, "measure"):
        return result
    guide = yaml.safe_load((config.data_root() / TEXT_DIR / OUTPUT_FILE).read_text())
    kept = {name: value for name, value in result.items() if name not in guide["detail"]}
    short = layer.removeprefix("canvas-") if layer else None
    for name in guide["layer"] if short else ():
        held = result.get(name)
        own = next((held[key] for key in (short, f"canvas-{short}") if isinstance(held, dict) and key in held), None)
        if own is not None:
            kept[name] = {short: own}
    omitted = [name for name in result if name not in kept]
    if not omitted:
        return result
    return {**kept, "omitted": guide["note"].format(omitted=", ".join(omitted), example=result.get("example", "<example>"))}


def run(
    example: str | None,
    action: str | None,
    file: str | None,
    box: str | None,
    layer: str | None,
    steps: bool = False,
    exclude: str | None = None,
    crop: bool = False,
    raw_image: bool = False,
    row: int | None = None,
    column: int | None = None,
    add: str | None = None,
    colour: str | None = None,
    surfaces: list[str] | None = None,
    radius: int | None = None,
    regions: str | None = None,
    profile: str | None = None,
    chosen_elements: str | None = None,
    names: str | None = None,
    typography: str | None = None,
    design: str | None = None,
    palette: str | None = None,
):
    if colour is not None and (action != "background" or not example or file or steps):
        raise ProjectError("--colour requires `example <example> background`")
    if surfaces and (action != "background" or not example or file or steps):
        raise ProjectError("--surface requires `example <example> background`")
    if radius is not None and (action != "canvas" or not example or not box or file or steps):
        raise ProjectError("--radius requires `example <example> canvas --box left,top,right,bottom`")
    if regions is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--regions requires `example <example> layers --layer <name>`")
    if chosen_elements is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--elements requires `example <example> layers --layer <name>`")
    if names is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--names requires `example <example> layers --layer <name>`")
    if typography is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--typography requires `example <example> layers --layer <name>`")
    if design is not None and (action != "layers" or not example or not layer or file or steps):
        raise ProjectError("--design requires `example <example> layers --layer header|navigation|slicers|figures|chart-area|controls`")
    if palette is not None and (action != "layers" or not example or layer not in ("chart-area", "canvas-chart-area") or file or steps):
        raise ProjectError("--palette requires `example <example> layers --layer chart-area`")
    if action == "measure" and layer and any(value is not None for value in (exclude, add)):
        raise ProjectError("measure --layer cannot combine with layer edits")
    if steps:
        return (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()
    root = catalog.resolve(None, Path.cwd())
    if file:
        added = catalog.add_example(root, file)
        return {**({"already_stored": True} if added.get("already_stored") else {}), **state(root, added["example"])}
    if example is None:
        listed = catalog.examples(root)
        if not listed:
            return {"examples": [], "next": _next("no_examples", "", "")}
        context = visual_vocabulary.read(root)
        states = [_locked_state(root, entry, context) for entry in listed]
        summaries = [
            {
                key: value
                for key, value in item.items()
                if key in ("example", "extension", "shared_utc", "stage", "pending", "unmeasured", "unnamed", "untyped", "undecided", "absent", "reviewed")
            }
            for item in states
        ]
        unfinished = next(
            (
                item
                for item in states
                if item["pending"] or item["unmeasured"] or item["unnamed"] or item["untyped"] or item["undecided"] or not item["reviewed"]
            ),
            None,
        )
        return {"examples": summaries, "next": unfinished["next"] if unfinished else _next("all_staged", "", "")}
    entry = _entry(root, example)
    with _example_lock(root, entry["example"]):
        if action is None:
            return _state(root, entry, visual_vocabulary.read(root))
        stage = catalog.example_stage(root, entry["example"])
        stage.mkdir(parents=True, exist_ok=True)
        raw = catalog.example_raw(root, entry)
        if action == "measure":
            return _measure(raw, stage, box, crop, raw_image, row, column, layer, profile)
        context = visual_vocabulary.read(root)
        if action == "review":
            result = _review(stage, context)
        elif action == "render":
            result = _render(stage, context)
        elif action == "canvas":
            result = _canvas(raw, stage, box, radius)
        elif action == "background":
            result = _background(stage, context, colour, surfaces)
        else:
            result = _layers(stage, context, layer, box, exclude, add, regions, chosen_elements, names, typography, design, palette)
        current = _state(root, entry, context)
        if action == "layers" and (
            any((layer, box, exclude, add)) or any(value is not None for value in (regions, chosen_elements, names, typography, design, palette))
        ):
            return {
                "example": entry["example"],
                "stage": current["stage"],
                **result,
                **{
                    name: current[name]
                    for name in (
                        "pending",
                        "unmeasured",
                        "unnamed",
                        "untyped",
                        "undecided",
                        "design_choices",
                        "text_layout",
                        "text_layout_problems",
                        "palette",
                        "slicer_modes",
                        "visual_kinds",
                        "absent",
                        "reviewed",
                        "warnings",
                        "resolved_warnings",
                    )
                },
                **({"font_stacks": current["font_stacks"]} if current.get("font_stacks") else {}),
                **({"control_icons": current["control_icons"], "control_bindings": current["control_bindings"]} if current.get("control_icons") else {}),
                "next": _next(
                    "refined_pending"
                    if current["pending"]
                    else "unmeasured"
                    if current["unmeasured"]
                    else "unnamed"
                    if current["unnamed"]
                    else "untyped"
                    if current["untyped"]
                    else "undecided"
                    if current["undecided"]
                    else "refined_warnings"
                    if current["warnings"]
                    else "refined_review",
                    entry["example"],
                    current["stage"],
                    current["pending"],
                    unnamed=current["unnamed"],
                    untyped=current["untyped"],
                    undecided=current["undecided"],
                ),
            }
        return {**result, **current}


def targets() -> dict:
    data = yaml.safe_load((config.data_root() / TEXT_DIR / TARGETS_FILE).read_text()) or {}
    if not isinstance(data, dict):
        raise ProjectError(f"{TARGETS_FILE}: expected a target mapping")
    for name, target in data.items():
        if not isinstance(target, dict) or target.get("step") not in ACTIONS or (target["step"] == "layers" and target.get("layer") not in constants.LAYERS):
            raise ProjectError(f"{TARGETS_FILE}: target {name} names a step or layer the writer does not have")
        if "slot" in target and target["slot"] not in slots.ROLES:
            raise ProjectError(f"{TARGETS_FILE}: target {name} names a slot role no template holds; the roles are {', '.join(slots.ROLES)}")
        labels = target.get("names", [])
        if not isinstance(labels, list) or any(label not in slots.ROLES for label in labels) or (labels and "slot" not in target):
            raise ProjectError(f"{TARGETS_FILE}: target {name} names its elements by the slot roles a template holds: {', '.join(slots.ROLES)}")
        text_runs = target.get("text_runs", {})
        if not isinstance(text_runs, dict) or any(label not in labels or run not in report_theme.TEXT_RUNS for label, run in text_runs.items()):
            raise ProjectError(f"{TARGETS_FILE}: target {name} maps named elements to text runs the report writer uses")
        if "design" in target and (
            target["step"] != "layers"
            or target["design"] not in ("header", "navigation", "slicer", "figure", "visual", "control")
            or target.get("slot") != target["design"]
        ):
            raise ProjectError(f"{TARGETS_FILE}: target {name} design must match its header, navigation, slicer, figure, visual or control slot")
        for measured in ("parts", "marks"):
            if not isinstance(target.get(measured, False), bool):
                raise ProjectError(
                    f"{TARGETS_FILE}: target {name} says whether its elements' {measured} are measured with `{measured}: true` or `{measured}: false`"
                )
        children = target.get("cutouts", [])
        if not isinstance(children, list):
            raise ProjectError(f"{TARGETS_FILE}: target {name} needs a list of child targets for cutouts")
        for child in children:
            spec = data.get(child) if isinstance(child, str) else None
            if target["step"] != "layers" or not isinstance(spec, dict) or spec.get("step") != "layers" or spec.get("layer") not in CHILD_EXCLUDES:
                raise ProjectError(f"{TARGETS_FILE}: target {name} names an invalid child layer {child}")
    settled = set()

    def visit(name: str, ancestors: tuple[str, ...]) -> None:
        if name in ancestors:
            raise ProjectError(f"{TARGETS_FILE}: cutout hierarchy contains a cycle through {name}")
        if name not in settled:
            for child in data[name].get("cutouts", []):
                visit(child, (*ancestors, name))
            settled.add(name)

    for name in data:
        visit(name, ())
    return data


def state(root: Path, example: str) -> dict:
    return _locked_state(root, _entry(root, example), visual_vocabulary.read(root))


def _locked_state(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    with _example_lock(root, entry["example"]):
        return _state(root, entry, context)


def arrangement(root: Path, example: str) -> dict:
    entry = _entry(root, example)
    stage = catalog.example_stage(root, entry["example"])
    with _example_lock(root, entry["example"]):
        return _arrangement(root, entry, stage)


def _arrangement(root: Path, entry: dict, stage: Path) -> dict:
    record = manifest(stage)
    if _generation(stage) or not record.get(REVIEWED):
        raise ProjectError(f"example {entry['example']} is not staged and reviewed; `spotultra example {entry['example']}` gives its next step")
    left, top, right, bottom = record["targets"]["canvas-content"]["box"]
    specs = targets()
    placed = {name: record["targets"][name] for name, spec in specs.items() if spec.get("slot") and record["targets"][name]["status"] == CAPTURED}
    unmeasured = [name for name, target in placed.items() if not target.get("elements")]
    if unmeasured:
        raise ProjectError(
            f"example {entry['example']} records no elements for {', '.join(unmeasured)}; run `spotultra example {entry['example']} render`, "
            "check each layer's elements against its image and review again"
        )
    unnamed = _unnamed(record, specs)
    if unnamed:
        raise ProjectError(
            f"example {entry['example']} has not named the elements of {'; '.join(unnamed)}; `spotultra example {entry['example']}` gives its next step"
        )
    untyped = _untyped(record, specs)
    if untyped:
        raise ProjectError(
            f"example {entry['example']} has no reviewed typography for {'; '.join(untyped)}; record it with `layers --layer <layer> --typography '<JSON>'`"
        )
    context = visual_vocabulary.read(root)
    undecided = _undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(
            f"example {entry['example']} has no reviewed design choices for {', '.join(undecided)}; record them with `layers --layer <layer> --design '<JSON>'`"
        )
    layout_problems = _text_layout_problems(stage, record, specs)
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
                placed_box = example_layout.placed(record["text_layout"]["rooms"][name][role], example_layout.alignment(target, role)) if role else box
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
    if example_navigation.detailed(nav_design):
        regions["navigation"] = [tuple(item["box"]) for item in nav_design["items"]]
    background = constants.BACKGROUND_FILE if record["targets"]["canvas-background"].get("kind") == "image" else None
    asset_names = [name for key, target in placed.items() if specs[key].get("design") == "header" for name in target.get("header_assets", {})]
    if example_navigation.detailed(nav_design) and nav_design["surface"]:
        background = example_navigation.NEUTRAL
        asset_names.append(example_navigation.MARKER)
    if background:
        asset_names.append(background)
    try:
        assets = {name: _staged_asset(stage, name).read_bytes() for name in asset_names}
    except OSError as error:
        raise ProjectError(f"could not read reviewed example assets: {error}") from None
    return {
        "example": entry["example"],
        "example_source": {
            "example": entry["example"],
            "raw_sha256": entry["sha256"],
            "stage_sha256": hashlib.sha256((stage / STAGE_FILE).read_bytes()).hexdigest(),
        },
        "size": (right - left, bottom - top),
        "colour": record["targets"]["canvas-background"].get("colour"),
        "background": background,
        "assets": assets,
        "logo_assets": [name for key, target in placed.items() if specs[key].get("design") == "header" for name in example_headers.logo_assets(target)],
        "regions": regions,
        "slicers": [style for name, target in placed.items() if specs[name].get("design") == "slicer" for style in target["slicer_styles"]],
        "visuals": [style for name, target in placed.items() if specs[name].get("design") == "visual" for style in target["visual_styles"]],
        "figures": [style for name, target in placed.items() if specs[name].get("design") == "figure" for style in target["figure_styles"]],
        "headers": [item for name, target in placed.items() if specs[name].get("design") == "header" for item in target.get("header_visuals", [])],
        "controls": [item for name, target in placed.items() if specs[name].get("design") == "control" for item in target["control_visuals"]],
        "navigation": next((example_choices.navigation(placed[name]) for name in placed if specs[name].get("design") == "navigation"), None),
        "navigation_samples": next((example_choices.navigation_samples(placed[name]) for name in placed if specs[name].get("design") == "navigation"), []),
        "text_runs": text_runs,
        "palette": _example_palette(record, specs)["value"],
    }


def _unnamed(record: dict, specs: dict) -> list[str]:
    out = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        missing = [label for label in spec.get("names", []) if label not in entry.get("names", {})]
        if entry["status"] == CAPTURED and missing:
            out.append(f"{spec['layer']} ({', '.join(missing)})")
    return out


def _named(entry: dict, spec: dict, value: str) -> dict:
    labels = spec.get("names", [])
    if not labels:
        raise ProjectError(f"--names: the {spec['layer']} layer takes no names")
    if entry["status"] != CAPTURED:
        raise ProjectError(f"--names: the {spec['layer']} layer is {entry['status']}; set its regions before naming its elements")
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"--names must be a JSON object: {error}") from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(f"--names states every name the {spec['layer']} layer takes, {', '.join(labels)}, each an element box or null")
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


def _untyped(record: dict, specs: dict) -> list[str]:
    out = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        missing = [
            label
            for label in spec.get("text_runs", {})
            if entry.get("names", {}).get(label) is not None and report_theme.text_run_problems(entry.get("typography", {}).get(label), require_typography=True)
        ]
        if entry["status"] == CAPTURED and missing:
            out.append(f"{spec['layer']} ({', '.join(missing)})")
    return out


def _typography(entry: dict, spec: dict, value: str) -> dict:
    labels = [label for label in spec.get("text_runs", {}) if entry.get("names", {}).get(label) is not None]
    if entry["status"] != CAPTURED or not labels:
        raise ProjectError("--typography requires captured, named text elements; set --names first")
    try:
        given = json.loads(value)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"--typography must be a JSON object: {error}") from None
    if not isinstance(given, dict) or set(given) != set(labels):
        raise ProjectError(f"--typography states every present named text element: {', '.join(labels)}")
    problems = [f"`{label}{problem}" for label in labels for problem in report_theme.text_run_problems(given[label], require_typography=True)]
    if problems:
        raise ProjectError("--typography: " + "; ".join(problems))
    return {label: {"fontStyle": "normal", "textDecoration": "none", **style} for label, style in given.items()}


def _undecided(record: dict, specs: dict, context: visual_vocabulary.DesignCatalog, stage: Path) -> list[str]:
    modes, registry, authoring = context.modes, context.registry, context.authoring
    missing = []
    for name, spec in specs.items():
        entry = record["targets"][name]
        if entry["status"] != CAPTURED or not spec.get("design"):
            continue
        try:
            example_choices.validate(entry, spec["design"], entry.get("design"), modes, registry, authoring)
            if spec["design"] == "navigation" and example_navigation.review_problems(stage, entry):
                missing.append(spec["layer"])
            if spec["design"] == "header" and (example_headers.problems(entry) or _header_asset_problems(stage, entry)):
                missing.append(spec["layer"])
            if spec["design"] == "figure" and example_figures.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == "control" and example_controls.problems(entry):
                missing.append(spec["layer"])
            if spec["design"] == "slicer" and example_slicers.problems(entry, modes):
                missing.append(spec["layer"])
            if spec["design"] == "visual" and example_visuals.problems(entry, registry, authoring):
                missing.append(spec["layer"])
        except ProjectError:
            missing.append(spec["layer"])
    return missing


def _staged_asset(stage: Path, name: str) -> Path:
    path = storage.child_path(stage, name)
    if path.is_symlink():
        raise ProjectError(f"{path}: a reviewed image asset cannot be a symbolic link")
    return path


def _header_asset_problems(stage: Path, entry: dict) -> list[str]:
    expected = set(example_headers.asset_names(entry))
    held = entry.get("header_assets", {})
    if not isinstance(held, dict) or set(held) != expected:
        return ["header image assets are missing or stale"]
    problems = []
    for name, digest in held.items():
        path = _staged_asset(stage, name)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"header image asset {name} is missing or stale")
    return problems


def _palette(found: list[dict]) -> list[str]:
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


def _example_palette(record: dict, specs: dict) -> dict:
    charts = [record["targets"][name] for name, spec in specs.items() if spec.get("marks") and record["targets"][name]["status"] == CAPTURED]
    chosen = next((entry["palette"] for entry in charts if "palette" in entry), None)
    found = _palette([element for entry in charts for element in example_choices.elements(entry)])
    return {"value": chosen if chosen is not None else found, "source": "chosen" if chosen is not None else "measured"}


def _close(first: str, second: str) -> bool:
    return shades.colour_distance(shades.parse_colour(first), shades.parse_colour(second)) <= constants.CONTENT_TOLERANCE


def _example_lock(root: Path, example: str):
    return storage.lock(catalog.examples_home(root) / catalog.EXAMPLES_LOCKS_DIR / f"{example}.lock")


def _state(root: Path, entry: dict, context: visual_vocabulary.DesignCatalog) -> dict:
    example = entry["example"]
    stage = catalog.example_stage(root, example)
    record = manifest(stage)
    specs = targets()
    status = {name: target["status"] for name, target in record["targets"].items()}
    by_step = {step: [n for n, t in specs.items() if t["step"] == step] for step in ACTIONS}
    pending = [n for n, s in status.items() if s == PENDING]
    unmeasured = [name for name, spec in specs.items() if spec.get("slot") and status[name] == CAPTURED and not record["targets"][name].get("elements")]
    unnamed = _unnamed(record, specs)
    untyped = _untyped(record, specs)
    undecided = _undecided(record, specs, context, stage)
    layout_problems = _text_layout_problems(stage, record, specs)
    guidance = yaml.safe_load((config.data_root() / TEXT_DIR / DESIGN_FILE).read_text())
    designs = {
        spec["layer"]: {
            "recorded": record["targets"][name].get("design"),
            **_design_suggestion(record["targets"][name], spec["design"], context.modes, guidance, context.registry, context.authoring),
        }
        for name, spec in specs.items()
        if spec.get("design") and record["targets"][name]["status"] == CAPTURED
    }
    warning_state = _warning_projection(record)
    key = (
        "unmeasured"
        if unmeasured
        else "unnamed"
        if unnamed
        else "untyped"
        if untyped
        else "undecided"
        if undecided
        else "text_layout"
        if layout_problems
        else "staged"
        if record.get(REVIEWED)
        else "review_warnings"
        if warning_state["warnings"]
        else "review"
    )
    for step, names in by_step.items():
        if any(n in pending for n in names):
            key = "unconfirmed" if step == "layers" and record.get("layers_run") else f"no_{step}"
            break
    generation = _generation(stage)
    font_stacks = (
        context.fonts
        if untyped
        or any(
            spec.get("design") in ("header", "figure", "slicer", "visual", "control", "navigation") and spec.get("layer") in undecided
            for spec in specs.values()
        )
        else {}
    )
    return {
        **entry,
        "stage": str(stage),
        "targets": status,
        "captured": [n for n, s in status.items() if s == CAPTURED],
        "absent": [n for n, s in status.items() if s == ABSENT],
        "pending": pending,
        "unmeasured": unmeasured,
        "unnamed": unnamed,
        "untyped": untyped,
        "undecided": undecided,
        "design_choices": designs,
        "control_icons": list(report_controls.ICON_SHAPES),
        "control_bindings": list(report_controls.BINDING_TYPES),
        "text_layout": record.get("text_layout"),
        "text_layout_problems": layout_problems,
        "slicer_modes": list(context.modes),
        "visual_kinds": {
            name: {"kind": visual["style"], "visual": visual["visual"], "options": sorted(report_theme.visual_options(visual))}
            for name, visual in context.vocabulary.items()
        },
        "palette": _example_palette(record, specs),
        **({"font_stacks": font_stacks} if font_stacks else {}),
        "reviewed": None if generation or unmeasured or unnamed or untyped or undecided or layout_problems else record.get(REVIEWED),
        **({"generation_incomplete": generation} if generation else {}),
        **warning_state,
        "next": _next(
            "incomplete_generation" if generation else key,
            example,
            str(stage),
            pending,
            _generation_retry(generation) if generation else "",
            unnamed,
            untyped,
            undecided,
        ),
    }


def _text_layout_problems(stage: Path, record: dict, specs: dict) -> list[str]:
    problems = example_layout.problems(record, specs)
    layout = record.get("text_layout")
    if isinstance(layout, dict) and layout.get("file") == example_layout.OVERLAY_FILE and not (stage / example_layout.OVERLAY_FILE).is_file():
        problems.append("the staged text layout image is missing")
    return problems


def _design_suggestion(entry: dict, kind: str, modes: dict, guidance: dict, registry: dict, authoring: dict) -> dict:
    suggested = example_choices.suggest(entry, kind, modes, registry)
    if kind == "visual":
        chosen = {
            panel["visual"]
            for panel in entry.get("design") or []
            if isinstance(panel, dict) and isinstance(panel.get("visual"), str) and panel["visual"] in registry
        }
        suggested["observations"] = {
            name: example_visuals.observations(authoring.get(registry[name]["visual"], {}), guidance["chart_evidence"]) for name in sorted(chosen)
        }
    if kind == "navigation" and suggested["item_design"]["items"]:
        suggested["state_samples"] = suggested["value"]
        suggested["value"] = suggested.pop("item_design")
    return {**suggested, "uncertainties": [guidance[key] for key in suggested["uncertainties"]]}


def manifest(stage: Path) -> dict:
    path = stage / STAGE_FILE
    record: dict = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text())
        except ValueError as e:
            raise ProjectError(f"{path}: invalid JSON: {e}") from None
        record = data if isinstance(data, dict) else {}
    listed = record.get("targets") if isinstance(record.get("targets"), dict) else {}
    record["targets"] = {name: listed.get(name) or {"status": PENDING} for name in targets()}
    return record


def _entry(root: Path, example: str) -> dict:
    listed = catalog.examples(root)
    found = [e for e in listed if e["example"] == example or e["example"].startswith(example)]
    if len(found) != 1:
        known = ", ".join(e["example"] for e in listed) or "none"
        raise ProjectError(f"no example {example!r} in the catalog; known: {known}")
    return found[0]


def _next(
    key: str,
    example: str,
    stage: str,
    pending: list[str] | None = None,
    retry: str = "",
    unnamed: list[str] | None = None,
    untyped: list[str] | None = None,
    undecided: list[str] | None = None,
) -> str:
    return next_step(
        key,
        example=example,
        stage=stage,
        pending=", ".join(pending or []),
        retry=retry,
        unnamed="; ".join(unnamed or []),
        untyped="; ".join(untyped or []),
        undecided=", ".join(undecided or []),
    )


def next_step(key: str, **values: str) -> str:
    texts = yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}
    return texts[key].format(**values)


def _measure(
    raw: Path, stage: Path, box: str | None, crop: bool, raw_image: bool, row: int | None, column: int | None, layer: str | None, profile: str | None
) -> dict:
    if layer:
        if box is not None or (crop and layer.removeprefix("canvas-") != "figures") or raw_image or row is not None or column is not None or profile:
            raise ProjectError("measure --layer inspects a complete saved layer; omit --box, --crop, --raw, --row, --column and --profile")
        return _measure_layer(stage, layer, crop)
    if profile and (not box or row is not None or column is not None):
        raise ProjectError("measure --profile lists the content extent of every row or column of --box; give --box and omit --row and --column")
    canvas_path = stage / constants.CANVAS_FILE
    on_raw = raw_image or not canvas_path.is_file()
    if not on_raw:
        _require_generation(stage)
    image = framing.load(raw if on_raw else canvas_path)
    back_path = stage / constants.BACKGROUND_FILE
    back = framing.load(back_path) if not on_raw and back_path.is_file() else None
    out: dict = {"image": "raw" if on_raw else constants.CANVAS_FILE, "size": list(image.size)}
    if on_raw and image.info.get("input_normalization"):
        out["input_normalization"] = image.info["input_normalization"]
    if row is not None and column is not None:
        raise ProjectError("measure: --row or --column, not both")
    if row is not None or column is not None:
        bounds = framing.parse_box(box, image.size) if box else (0, 0, *image.size)
        out["line"] = measure.line(image, row, column, bounds)
        if crop:
            out.update(_measured_crop(image, stage, bounds, on_raw))
        return out
    if box:
        chosen = framing.parse_box(box, image.size)
        out["region"] = measure.region(image, back, chosen, compare_background=True, profile_axis=profile)
        if crop:
            out.update(_measured_crop(image, stage, chosen, on_raw))
        return out
    if on_raw:
        candidate: dict = {}
        chosen_box, colour = framing.canvas_choice(image, candidate)
        out["frame"] = measure.frame(image, chosen_box, candidate)
        out["canvas_box"] = list(chosen_box)
        out["dominant_colour"] = shades.hex_colour(colour)
    else:
        record = manifest(stage)
        finding = record["targets"]["canvas-background"]
        if back is not None:
            out["canvas_colour"] = finding.get("colour")
            out["background"] = {
                key: finding[key] for key in ("kind", "colour", "bands", "varies_across", "side_surfaces", "coverage", "chosen") if key in finding
            }
            out.update(_warning_projection(record))
        else:
            out["dominant_colour"] = shades.hex_colour(shades.canvas_colour(image, (0, 0, *image.size)))
            out["note"] = (
                "run the background step before measuring regions against the backing; "
                "`measure --raw` lists the runs of colour inward from each edge of the raw image"
            )
    if crop:
        out.update(_measured_crop(image, stage, (0, 0, *image.size), on_raw))
    return out


def _measure_layer(stage: Path, layer: str, crop: bool = False) -> dict:
    specs = targets()
    by_layer = {spec["layer"]: name for name, spec in specs.items() if spec["step"] == "layers"}
    name = layer.removeprefix("canvas-")
    if name not in by_layer:
        raise ProjectError(f"unknown semantic layer {layer!r}: choose from {', '.join(by_layer)}")
    _require_generation(stage, semantic=True)
    canvas = _canvas_image(stage)
    record = manifest(stage)
    _derived_excludes(record, specs)
    target = by_layer[name]
    entry = record["targets"][target]
    if entry["status"] != CAPTURED:
        raise ProjectError(f"{target} is {entry['status']}; there is no captured layer to inspect")
    path = stage / f"{target}.png"
    regions = [tuple(box) for box in entry["regions"]]
    excludes = [tuple(box) for box in _visible_excludes(entry)]
    try:
        data = path.read_bytes()
        with Image.open(BytesIO(data)) as image:
            image.load()
            inspection = rendering.inspect_layer(canvas, image, regions, excludes)
    except (OSError, ValueError) as error:
        raise ProjectError(f"{path}: could not inspect saved layer: {error}") from None
    figure_parts = {}
    if name == "figures":
        coverage = example_figures.coverage(entry)
        figure_parts["coverage"] = coverage
        if crop:
            overlay = stage / LOOK_DIR / "figure-parts.png"
            _publish_png(rendering.figure_parts(canvas, coverage), overlay, "figure parts overlay")
            figure_parts["parts_overlay"] = str(overlay)
    generation = _generation(stage)
    return {
        **figure_parts,
        "target": target,
        "file": str(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "regions": [list(box) for box in regions],
        "excludes": [list(box) for box in excludes],
        "elements": entry.get("elements", []),
        "names": entry.get("names", {}),
        "typography": entry.get("typography", {}),
        "design": entry.get("design"),
        "design_samples": entry.get("design_samples", []),
        **({"navigation_files": entry["navigation_files"]} if entry.get("navigation_files") else {}),
        **({"navigation_bounds": entry["navigation_bounds"]} if entry.get("navigation_bounds") else {}),
        "figure_styles": entry.get("figure_styles", []),
        "slicer_styles": entry.get("slicer_styles", []),
        "visual_styles": entry.get("visual_styles", []),
        "control_visuals": entry.get("control_visuals", []),
        "header_visuals": entry.get("header_visuals", []),
        "header_assets": entry.get("header_assets", {}),
        "palette": entry.get("palette"),
        "text_layout": record.get("text_layout"),
        "text_layout_problems": _text_layout_problems(stage, record, specs),
        "inspection": inspection,
        **({"generation_incomplete": generation} if generation else {}),
    }


def _measured_crop(image, stage: Path, bounds, on_raw: bool) -> dict:
    home = stage / LOOK_DIR
    path = home / f"{'raw' if on_raw else 'canvas'}-{'-'.join(str(value) for value in bounds)}.png"
    _publish_png(measure.look(image, bounds), path, "measured crop")
    return {"look": str(path), "look_box": list(bounds)}


def _warning_projection(record: dict) -> dict:
    active, details = [], []
    canvas = record["targets"].get("canvas-content", {})
    cleanup = canvas.get("frame_cleanup", {})
    for uncertainty in cleanup.get("uncertain", []):
        corner = uncertainty["corner"]
        box = canvas["box"]
        width, height = box[2] - box[0], box[3] - box[1]
        reach = min(width, height, max(cleanup.get("corners", {}).get(corner, 0), min(width, height) // 2))
        left = width - reach if corner.endswith("right") else 0
        top = height - reach if corner.startswith("bottom") else 0
        message = f"canvas frame corner {corner} remains unchanged because its boundary could not be separated from content."
        active.append(message)
        details.append(
            {
                "id": f"frame-{corner}",
                "code": "ambiguous-frame-corner",
                "status": "active",
                "message": message,
                "regions": [[left, top, left + reach, top + reach]],
            }
        )
    frame = canvas.get("frame_candidate")
    if frame and not canvas.get("chosen"):
        message = _guidance()["frame_candidate"][frame["rejection"]]["message"].format(box=frame["box"])
        active.append(message)
        details.append({"id": "frame-candidate", "code": "ambiguous-frame", "status": "active", "message": message, "regions": [frame["box"]]})
    size = record.get("canvas_size") or canvas.get("size")
    if not size and canvas.get("box"):
        box = canvas["box"]
        size = [box[2] - box[0], box[3] - box[1]]
    background = record["targets"].get("canvas-background", {})
    if not background.get("chosen"):
        for index, span in enumerate(background.get("side_disagreement", []), 1):
            top, bottom = span["rows"]
            message = (
                f"Background rows {top} to {bottom}: the left margin is {span['left']} and the right margin {span['right']}, "
                "so the estimate there is one row colour "
                "where the backing may vary across or hold a side surface. Measure empty gaps in those rows and supply --colour or --surface if they differ."
            )
            active.append(message)
            details.append(
                {
                    "id": f"background-sides-{index}",
                    "code": "ambiguous-background-sides",
                    "status": "active",
                    "source": "current-background-sampling",
                    "message": message,
                    "regions": [[0, top, size[0], bottom]] if size else None,
                }
            )
    for index, uncertainty in enumerate(background.get("sampling_uncertainty", []), 1):
        top, bottom = uncertainty["rows"]
        message = f"Background reconstruction is uncertain in canvas rows {top} to {bottom}: unmasked margin samples were insufficient."
        active.append(message)
        details.append(
            {
                "id": f"background-samples-{index}",
                "code": "ambiguous-background-samples",
                "status": "active",
                "source": "current-background-sampling",
                "message": message,
                "regions": [[0, top, size[0], bottom]] if size else None,
            }
        )
    captures = {spec["layer"]: record["targets"][name] for name, spec in targets().items() if spec["step"] == "layers" and name in record["targets"]}
    for panel_index, panel in enumerate(captures.get("chart-area", {}).get("design") or [], 1):
        if not isinstance(panel, dict) or not panel.get("visual") or slots.appearance_gaps(panel.get("unrepresented", []), "chart"):
            continue
        for gap_index, gap in enumerate(panel.get("unrepresented", []), 1):
            message = f"{panel['visual']}: unrepresented source feature {gap['feature']!r} at {gap['box']}"
            active.append(message)
            details.append(
                {
                    "id": f"visual-{panel_index}-gap-{gap_index}",
                    "code": "unrepresented-chart-feature",
                    "status": "active",
                    "message": message,
                    "regions": [gap["box"]],
                }
            )
    figures = captures.get("figures", {})
    if figures.get("design"):
        for index, card in enumerate(example_figures.coverage(figures), 1):
            if card["unassigned"]:
                message = f"Figure {index} has {len(card['unassigned'])} detected parts without a role. Inspect them with measure --layer figures --crop."
                active.append(message)
                details.append(
                    {"code": "unassigned-figure-parts", "status": "active", "message": message, "regions": [card["box"]], "parts": card["unassigned"]}
                )
            for child in card["unsupported_components"]:
                message = f"Figure {index} includes an unsupported component: {child['reason']}"
                active.append(message)
                details.append({"code": "unsupported-figure-component", "status": "active", "message": message, "regions": [child["box"]]})
    for overlap in _role_overlaps(captures, (0, 0, *size) if size else None):
        first, second = overlap["roles"]
        message = f"Current captured {first} and {second} regions share {overlap['overlap_pixels']} source pixels in a substantial cross-role overlap."
        active.append(message)
        details.append(
            {
                "id": f"role-{first}-{second}",
                "code": "role-overlap",
                "status": "active",
                "source": "current-capture-geometry",
                "message": message,
                **overlap,
            }
        )
    sizes = _guidance()["text_size"]
    for warning in (*example_layout.fit_warnings(record), *example_layout.size_warnings(record, sizes)):
        active.append(warning["message"])
        details.append(warning)
    return {"warnings": active, "resolved_warnings": [], "warning_details": details}


def _role_overlaps(captures: dict, bounds=None) -> list[dict]:
    visible = {}
    for role, entry in captures.items():
        if role not in constants.LAYERS or entry["status"] != CAPTURED:
            continue
        regions = []
        for region in entry.get("regions", []):
            original = _intersection(region, bounds) if bounds is not None else tuple(region)
            if original is None:
                continue
            pieces = _uncovered([original], [(_visible_excludes(entry), [])])
            area = sum(_rectangle_area(piece) for piece in pieces)
            if area:
                regions.append((original, pieces, area))
        visible[role] = regions
    out = []
    for (first, left), (second, right) in combinations(visible.items(), 2):
        conflicts = []
        for (one, one_pieces, one_area), (two, two_pieces, two_area) in ((one, two) for one in left for two in right):
            shared = [overlap for a in one_pieces for b in two_pieces if (overlap := _intersection(a, b)) is not None]
            if sum(_rectangle_area(piece) for piece in shared) < ROLE_OVERLAP_SHARE * min(one_area, two_area):
                continue
            dx = max(2, ROLE_OVERLAP_INSET * min(one[2] - one[0], two[2] - two[0]))
            dy = max(2, ROLE_OVERLAP_INSET * min(one[3] - one[1], two[3] - two[1]))
            core = _intersection((one[0] + dx, one[1] + dy, one[2] - dx, one[3] - dy), (two[0] + dx, two[1] + dy, two[2] - dx, two[3] - dy))
            if core is not None and any(_overlaps(piece, core) for piece in shared):
                conflicts.extend(shared)
        if conflicts:
            regions = _uncovered(conflicts, [])
            out.append({"roles": [first, second], "regions": regions, "overlap_pixels": sum(_rectangle_area(region) for region in regions)})
    return out


def _intersection(first, second):
    return (max(first[0], second[0]), max(first[1], second[1]), min(first[2], second[2]), min(first[3], second[3])) if _overlaps(first, second) else None


def _rectangle_area(box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def _uncovered(regions: list, areas: list[tuple[list, list]]) -> list[list[int]]:
    uncovered = []
    for region in regions:
        new = [tuple(region)]
        for existing in uncovered:
            new = [piece for candidate in new for piece in _subtract(candidate, existing)]
        uncovered.extend(new)
    for chosen, excludes in areas:
        visible = [tuple(region) for region in chosen]
        for exclusion in excludes:
            visible = [piece for region in visible for piece in _subtract(region, exclusion)]
        for region in visible:
            uncovered = [piece for candidate in uncovered for piece in _subtract(candidate, region)]
    return [list(region) for region in sorted(uncovered)]


def _within(box, region) -> bool:
    return region[0] <= box[0] and region[1] <= box[1] and box[2] <= region[2] and box[3] <= region[3]


def _overlaps(box, other) -> bool:
    return max(box[0], other[0]) < min(box[2], other[2]) and max(box[1], other[1]) < min(box[3], other[3])


def _subtract(box, other) -> list[tuple[int, int, int, int]]:
    if not _overlaps(box, other):
        return [tuple(box)]
    left, top, right, bottom = box
    x0, y0, x1, y1 = max(left, other[0]), max(top, other[1]), min(right, other[2]), min(bottom, other[3])
    return [
        piece
        for piece in ((left, top, x0, bottom), (x1, top, right, bottom), (x0, top, x1, y0), (x0, y1, x1, bottom))
        if piece[0] < piece[2] and piece[1] < piece[3]
    ]


def _visible_excludes(entry: dict) -> list:
    return [box for key in ("excludes", *CHILD_EXCLUDES.values()) for box in entry.get(key, [])]


def _derived_excludes(record: dict, specs: dict) -> list[str]:
    changed = []
    settled = set()

    def derive(target: str) -> None:
        if target in settled:
            return
        spec = specs[target]
        for child in spec.get("cutouts", []):
            derive(child)
        entry = record["targets"][target]
        previous = _visible_excludes(entry)
        for key in CHILD_EXCLUDES.values():
            entry.pop(key, None)
        for child in spec.get("cutouts", []):
            child_entry = record["targets"][child]
            if entry["status"] == CAPTURED and child_entry["status"] == CAPTURED:
                visible = _uncovered(child_entry["regions"], [(_visible_excludes(child_entry), [])])
                regions = [intersection for region in visible for body in entry["regions"] if (intersection := _intersection(region, body)) is not None]
                if regions:
                    entry[CHILD_EXCLUDES[specs[child]["layer"]]] = [list(region) for region in sorted(set(regions))]
        current = _visible_excludes(entry)
        if any(not _covered(box, [(current, [])]) for box in previous) or any(not _covered(box, [(previous, [])]) for box in current):
            changed.append(target)
        settled.add(target)

    for target, spec in specs.items():
        if spec["step"] == "layers":
            derive(target)
    return changed


def _covered(box: list[int], areas: list[tuple[list, list]]) -> bool:
    left, top, right, bottom = box
    xs, ys = {left, right}, {top, bottom}
    for regions, excludes in areas:
        for x0, y0, x1, y1 in [*regions, *excludes]:
            xs.update(x for x in (x0, x1) if left < x < right)
            ys.update(y for y in (y0, y1) if top < y < bottom)
    return all(
        any(
            any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in regions) and not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in excludes)
            for regions, excludes in areas
        )
        for x, _ in pairwise(sorted(xs))
        for y, _ in pairwise(sorted(ys))
    )


def _review(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    _require_generation(stage)
    record = manifest(stage)
    specs = targets()
    pending = [name for name, target in record["targets"].items() if target["status"] == PENDING]
    if pending:
        raise ProjectError(f"review comes last: {', '.join(pending)} still pending; set each with --box or mark it absent with --box none")
    unmeasured = [
        name
        for name, spec in specs.items()
        if spec.get("slot") and record["targets"][name]["status"] == CAPTURED and not record["targets"][name].get("elements")
    ]
    if unmeasured:
        raise ProjectError(f"review requires measured elements for {', '.join(unmeasured)}; run `example <example> render`, inspect and correct its elements")
    unnamed = _unnamed(record, specs)
    if unnamed:
        raise ProjectError(
            f"review comes after naming: {'; '.join(unnamed)} not yet stated; "
            "`layers --layer <layer> --names '{\"<name>\": [l,t,r,b], ...}'` states every name, each one of that layer's element boxes or null"
        )
    untyped = _untyped(record, specs)
    if untyped:
        raise ProjectError(f"review comes after typography: {'; '.join(untyped)} not yet stated; use `layers --layer <layer> --typography '<JSON>'`")
    undecided = _undecided(record, specs, context, stage)
    if undecided:
        raise ProjectError(f"review comes after design choices: {', '.join(undecided)} not yet stated; use `layers --layer <layer> --design '<JSON>'`")
    layout_problems = _text_layout_problems(stage, record, specs)
    if layout_problems:
        raise ProjectError(
            f"review requires current staged text layout: {'; '.join(layout_problems)}; run `example <example> render`, inspect and review again"
        )
    missing = [name for name, target in record["targets"].items() if target["status"] == CAPTURED and not (stage / target.get("file", "")).is_file()]
    if missing:
        record.pop(REVIEWED, None)
        _write(stage, record)
        raise ProjectError(f"review requires every captured image file: {', '.join(missing)} missing")
    record[REVIEWED] = _now()
    record["warnings_at_review"] = _warning_projection(record)["warnings"]
    _write(stage, record)
    return {"reviewed": record[REVIEWED], "warnings_at_review": record["warnings_at_review"]}


def _canvas(raw: Path, stage: Path, box: str | None, radius: int | None = None) -> dict:
    image = framing.load(raw)
    candidate: dict = {}
    chosen = framing.parse_box(box, image.size) if box else framing.canvas_box(image, candidate)
    if radius is not None:
        canvas, cleanup = framing.rounded_canvas(image, chosen, radius)
    else:
        canvas, cleanup = (framing.crop(image, chosen), {}) if box else framing.clean_frame_corners(image, chosen, candidate)
    record = manifest(stage)
    _begin_generation(stage, record, "canvas", list(chosen) if box else None, radius=radius)
    _publish_png(canvas, stage / constants.CANVAS_FILE, "canvas image")
    _reset(stage, record, ("background", "layers"))
    detail = {"box": list(chosen), "raw_size": list(image.size), "chosen": bool(box)}
    undecided = _guidance()["frame_candidate"].get(candidate.get("rejection"))
    if not box and undecided and all(side["outer_depth"] for side in candidate["sides"].values()):
        depths = {side: finding[undecided["depth"]] for side, finding in candidate["sides"].items()}
        inner = [depths["left"], depths["top"], image.size[0] - depths["right"], image.size[1] - depths["bottom"]]
        detail["frame_candidate"] = {"box": inner, "rejection": candidate["rejection"]}
    normalization = image.info.get("input_normalization")
    if normalization:
        detail["input_normalization"] = normalization
        alpha_corners = normalization.get("alpha_corners")
        if alpha_corners and list(chosen) == [0, 0, *image.size] and radius is None:
            cleanup = {**cleanup, "matte": normalization["alpha_matte"], "alpha_corners": alpha_corners}
            cleanup["corners"] = {name: max(cleanup.get("corners", {}).get(name, 0), value) for name, value in alpha_corners.items()}
    if cleanup.get("explicit_frame") or any(cleanup.get("corners", {}).values()):
        detail["frame_cleanup"] = cleanup
    record["targets"]["canvas-content"] = _captured(constants.CANVAS_FILE, detail)
    _write(stage, record)
    _finish_generation(stage)
    return {"wrote": constants.CANVAS_FILE, **detail}


def _background(stage: Path, context: visual_vocabulary.DesignCatalog, colour: str | None = None, surfaces: list[str] | None = None) -> dict:
    canvas = _canvas_image(stage)
    choices = [margins.parse_surface(value, canvas.size) for value in surfaces or []]
    base_colour = shades.hex_colour(shades.parse_colour(colour)) if colour is not None else None
    record = manifest(stage)
    cleanup = record["targets"]["canvas-content"].get("frame_cleanup", {})
    image, finding = margins.background(canvas, cleanup.get("corners"), cleanup, colour=base_colour, surfaces=choices)
    finding["coverage"] = measure.coverage(canvas, image)
    finding["chosen"] = colour is not None or bool(choices)
    _begin_generation(stage, record, "background", colour=base_colour, surfaces=[_surface_argument(choice) for choice in choices])
    _publish_png(image, stage / constants.BACKGROUND_FILE, "background image")
    kept = sorted(name for name, spec in targets().items() if spec["step"] == "layers" and record["targets"][name]["status"] == CAPTURED)
    if not kept:
        _reset(stage, record, ("layers",))
    record["targets"]["canvas-background"] = _captured(constants.BACKGROUND_FILE, finding)
    _write(stage, record)
    _finish_generation(stage)
    rendered = _render(stage, context) if kept else {}
    return {"wrote": constants.BACKGROUND_FILE, **finding, **({"layers_kept": kept, "layers_wrote": rendered.get("wrote", [])} if kept else {})}


def _layers(
    stage: Path,
    context: visual_vocabulary.DesignCatalog,
    layer: str | None,
    box: str | None,
    exclude: str | None,
    add: str | None,
    regions: str | None = None,
    chosen_elements: str | None = None,
    names: str | None = None,
    typography: str | None = None,
    design: str | None = None,
    palette: str | None = None,
) -> dict:
    _require_generation(stage)
    canvas = _canvas_image(stage)
    back = _background_image(stage)
    record = manifest(stage)
    record.pop(REVIEWED, None)
    specs = targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == "layers"}
    choices = {
        "box": box,
        "add": add,
        "exclude": exclude,
        "regions": regions,
        "elements": chosen_elements,
        "names": names,
        "typography": typography,
        "design": design,
        "palette": palette,
    }
    edits = [name for name, value in choices.items() if value is not None]
    layer = layer.removeprefix("canvas-") if layer else layer
    if layer or edits:
        if layer not in by_layer or len(edits) != 1:
            raise ProjectError(
                f"refine one layer: `--layer <{'|'.join(by_layer)}>` with one of `--box left,top,right,bottom` (or `--box none`), "
                "`--regions '[[left,top,right,bottom],...]'`, `--add left,top,right,bottom`, `--exclude left,top,right,bottom`, "
                "`--elements '[[left,top,right,bottom],...]'`, `--names '{\"<name>\": [left,top,right,bottom], ...}'`, "
                "`--typography '<JSON>'`, `--design '<JSON>'` or `--palette '<JSON>'`"
            )
        record.setdefault("layers_run", _now())
        target = by_layer[layer]
        touched = _refine(
            record,
            target,
            specs[target],
            edits[0],
            choices[edits[0]],
            canvas,
            context.modes,
            context.registry,
            context.authoring,
        )
    else:
        record["layers_run"] = _now()
        for target in by_layer.values():
            for name in record["targets"][target].get("header_assets", {}):
                _discard(stage, name)
            record["targets"][target] = {"status": PENDING}
        touched = list(by_layer.values())
    if design and layer == "navigation":
        reviewed = record["targets"][by_layer[layer]].get("design")
        if example_navigation.detailed(reviewed):
            example_navigation.assets(reviewed, back)
    for target in _derived_excludes(record, specs):
        if target not in touched:
            touched.append(target)
    _begin_generation(stage, record, "layers")
    wrote = _render_layer_files(stage, canvas, back, record, touched, specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(_warning_projection(record))
    _write(stage, record)
    _finish_generation(stage)
    return _layer_result(record, by_layer, wrote, canvas.size)


def _render(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    recovering = _generation(stage) is not None
    _require_generation(stage, semantic=True)
    canvas = _canvas_image(stage)
    back = _background_image(stage)
    record = manifest(stage)
    specs = targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == "layers"}
    if not recovering and not any(record["targets"][name]["status"] == CAPTURED for name in by_layer.values()):
        raise ProjectError("no captured layers to render: run `layers` first")
    _derived_excludes(record, specs)
    _begin_generation(stage, record, "render")
    wrote = _render_layer_files(stage, canvas, back, record, list(by_layer.values()), specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(_warning_projection(record))
    _write(stage, record)
    _finish_generation(stage)
    return {"geometry_source": "stored_regions", **_layer_result(record, by_layer, wrote, canvas.size)}


def _stage_text_layout(stage: Path, canvas, record: dict, specs: dict) -> list[str]:
    layout = example_layout.resolve(record, specs)
    wrote = []
    if layout["file"]:
        rooms = {f"{specs[target]['layer']}.{role}": room for target, named in layout["rooms"].items() for role, room in named.items()}
        _publish_png(rendering.text_layout(canvas, rooms), stage / example_layout.OVERLAY_FILE, "text layout image")
        wrote.append(example_layout.OVERLAY_FILE)
    else:
        _discard(stage, example_layout.OVERLAY_FILE)
    record["text_layout"] = layout
    return wrote


def _render_layer_files(stage: Path, canvas, back, record: dict, touched: list[str], specs: dict, context: visual_vocabulary.DesignCatalog) -> list[str]:
    wrote = []
    record["canvas_size"] = list(canvas.size)
    for target in touched:
        entry = record["targets"][target]
        file = f"{target}.png"
        if entry["status"] == CAPTURED:
            regions = [tuple(r) for r in entry["regions"]]
            excludes = [tuple(r) for r in _visible_excludes(entry)]
            layer = rendering.render(canvas, regions, excludes)
            _publish_png(layer, stage / file, "layer image")
            entry["elements"] = _layer_elements(canvas, back, layer, regions, entry.get("elements", []), specs[target])
            if "names" in entry:
                boxes = [element["box"] for item in entry["elements"] for element in item["items"]]
                entry["names"] = {label: box for label, box in entry["names"].items() if box is None or box in boxes}
            if "typography" in entry:
                entry["typography"] = {label: style for label, style in entry["typography"].items() if entry.get("names", {}).get(label) is not None}
            if "design_samples" in entry:
                entry["design_samples"] = [
                    {"box": sample["box"], "parent": sample["parent"], **elements.look(canvas, tuple(sample["box"]))}
                    for sample in example_choices.candidates(entry)
                    if "parent" in sample
                ]
            if "design" in entry:
                modes, registry, authoring = context.modes, context.registry, context.authoring
                kind = specs[target].get("design")
                images = {}
                try:
                    entry["design"] = example_choices.validate(entry, kind, entry["design"], modes, registry, authoring)
                    if kind == "header":
                        with Image.open(catalog.default_logo(catalog.find(stage))) as default:
                            images = example_headers.assets(entry, layer, default.convert("RGBA"))
                        entry["header_visuals"] = example_headers.materialize(entry, layer)
                        entry["header_visuals_source"] = example_headers.fingerprint(entry)
                    elif kind == "figure":
                        entry["figure_styles"] = example_figures.materialize(entry, layer)
                        entry["figure_styles_source"] = example_figures.fingerprint(entry)
                    elif kind == "control":
                        entry["control_visuals"] = example_controls.materialize(entry, layer)
                        entry["control_visuals_source"] = example_controls.fingerprint(entry)
                    elif kind == "slicer":
                        entry["slicer_styles"] = example_slicers.materialize(entry, layer, modes)
                        entry["slicer_styles_source"] = example_slicers.fingerprint(entry)
                    elif kind == "visual":
                        entry["visual_styles"] = example_visuals.materialize(entry, layer, registry, authoring)
                        entry["visual_styles_source"] = example_visuals.fingerprint(entry, registry, authoring)
                except ProjectError:
                    entry.pop("design")
                    for name in entry.pop("header_assets", {}):
                        _discard(stage, name)
                    entry.pop("header_visuals", None)
                    entry.pop("header_visuals_source", None)
                    entry.pop("figure_styles", None)
                    entry.pop("figure_styles_source", None)
                    entry.pop("control_visuals", None)
                    entry.pop("control_visuals_source", None)
                    entry.pop("slicer_styles", None)
                    entry.pop("slicer_styles_source", None)
                    entry.pop("visual_styles", None)
                    entry.pop("visual_styles_source", None)
                else:
                    if kind == "header":
                        for name, image in images.items():
                            _publish_png(image, stage / name, "header image asset")
                        for name in set(entry.get("header_assets", {})) - set(images):
                            _discard(stage, name)
                        entry["header_assets"] = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in images}
            if specs[target].get("design") == "navigation":
                _navigation_views(stage, entry, canvas, back, wrote)
            entry["file"] = file
            entry["mode"] = "RGBA"
            entry["size"] = list(canvas.size)
            entry["rendered_utc"] = _now()
            wrote.append(file)
        else:
            for name in entry.pop("header_assets", {}):
                _discard(stage, name)
            if specs[target].get("design") == "navigation":
                _navigation_views(stage, entry, canvas, back, wrote)
            _discard(stage, file)
    return wrote


def _navigation_views(stage: Path, entry: dict, canvas, background, wrote: list[str]) -> None:
    if entry.get("status") == CAPTURED:
        entry["navigation_bounds"] = example_navigation.measured_bounds(entry, background)
    design = entry.get("design")
    files = example_navigation.preview_images(design, canvas, background) if example_navigation.detailed(design) else {}
    hashes = {}
    for name in example_navigation.FILES:
        if name in files:
            path = stage / name
            _publish_png(files[name], path, "navigation review")
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            wrote.append(name)
        else:
            _discard(stage, name)
    if hashes:
        entry["navigation_files"] = hashes
        entry["navigation_source"] = example_navigation.digest(design)
    else:
        entry.pop("navigation_files", None)
        entry.pop("navigation_source", None)


def _layer_result(record: dict, by_layer: dict, wrote: list[str], size: tuple[int, int]) -> dict:
    selected = list(by_layer.values())
    regions = {t: ABSENT if record["targets"][t]["status"] == ABSENT else record["targets"][t].get("regions") for t in selected}
    excludes = {t: record["targets"][t].get("excludes", []) for t in selected if record["targets"][t].get("excludes")}
    found = {t: record["targets"][t]["elements"] for t in selected if record["targets"][t].get("elements")}
    named = {t: record["targets"][t]["names"] for t in selected if "names" in record["targets"][t]}
    typography = {t: record["targets"][t]["typography"] for t in selected if "typography" in record["targets"][t]}
    design = {t: record["targets"][t]["design"] for t in selected if "design" in record["targets"][t]}
    cutouts = {key: {t: record["targets"][t][key] for t in selected if record["targets"][t].get(key)} for key in CHILD_EXCLUDES.values()}
    return {
        "wrote": wrote,
        "canvas_size": list(size),
        "mode": "RGBA",
        "targets": {t: record["targets"][t]["status"] for t in selected},
        "regions": regions,
        "excludes": excludes,
        "elements": found,
        "names": named,
        "typography": typography,
        "design": design,
        "text_layout": record.get("text_layout"),
        **cutouts,
        "warnings": record.get("warnings", []),
        "warning_details": record.get("warning_details", []),
    }


def _layer_entry(regions: list, excludes: list, chosen: bool, held: list, names: dict | None) -> dict:
    if not regions:
        return {"status": ABSENT, "chosen": chosen, "at": _now()}
    detail = {"regions": [list(r) for r in regions], "excludes": [list(r) for r in excludes], "chosen": chosen, "elements": held}
    return _captured(None, {**detail, **({"names": names} if names is not None else {})})


def _layer_elements(canvas, back, layer, regions: list, held: list, spec: dict) -> list[dict]:
    chosen = {tuple(item["region"]): item for item in held if item.get("chosen")}
    found = []
    for region in regions:
        if region in chosen:
            record = {"region": list(region), "chosen": True}
            boxes = [tuple(element["box"]) for element in chosen[region]["items"]]
        else:
            measured = elements.measured(canvas, back, layer, region)
            record = {"region": list(region), "chosen": False, "backing": measured["backing"], "found": measured["found"]}
            boxes = slots.reading_order([tuple(box) for box in measured["boxes"]])
        found.append({**record, "items": [_element(canvas, layer, box, spec) for box in boxes]})
    return found


def _element(canvas, layer, box, spec: dict) -> dict:
    found = {"box": list(box), **elements.look(canvas, box)}
    if spec.get("marks"):
        found["marks"] = elements.marks(canvas, layer, box)
    if spec.get("parts"):
        inner = slots.reading_order([tuple(part) for part in elements.parts(canvas, layer, box)])
        found["parts"] = [{"box": list(part), **elements.look(canvas, part)} for part in inner]
    return found


def _chosen_elements(regions: list, boxes: list) -> list[dict]:
    held: dict = {region: [] for region in regions}
    for box in boxes:
        home = next((region for region in regions if _within(box, region)), None)
        if home is None:
            inside = [list(region) for region in regions]
            raise ProjectError(f"--elements: {list(box)} lies outside this layer's regions {inside}; an element sits inside one region")
        held[home].append(box)
    return [{"region": list(region), "chosen": True, "items": [{"box": list(box)} for box in slots.reading_order(found)]} for region, found in held.items()]


def _refine(
    record: dict, target: str, spec: dict, edit: str, value: str, canvas, modes: dict, registry: dict | None = None, authoring: dict | None = None
) -> list[str]:
    size = canvas.size
    entry = record["targets"][target]
    if edit == "palette":
        if not spec.get("marks") or entry["status"] != CAPTURED:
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
        if entry["status"] != CAPTURED:
            raise ProjectError("--design requires a captured layer; set its regions and elements first")
        try:
            given = json.loads(value)
        except (TypeError, ValueError, RecursionError) as error:
            raise ProjectError(f"--design must be JSON: {error}") from None
        if spec.get("design") == "navigation" and isinstance(given, dict) and set(given) == {"normal", "selected"}:
            entry["design_samples"] = _navigation_samples(entry, given, canvas)
        entry["design"] = example_choices.validate(entry, spec.get("design"), given, modes, registry, authoring)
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
        regions, excludes = ([] if value.strip().lower() == NONE else [framing.parse_box(value, size)]), []
    elif edit == "regions":
        regions, excludes = framing.parse_regions(value, size), []
    elif edit == "add":
        added = framing.parse_box(value, size)
        if added not in regions:
            regions.append(added)
    elif edit == "elements":
        if entry["status"] != CAPTURED:
            raise ProjectError(f"{target} is {entry['status']}; set its regions before its elements")
        held = _chosen_elements(regions, framing.parse_regions(value, size, "--elements"))
    else:
        excludes.append(framing.parse_box(value, size))
    record["targets"][target] = _layer_entry(regions, excludes, True, held, entry.get("names"))
    if "typography" in entry and record["targets"][target]["status"] == CAPTURED:
        record["targets"][target]["typography"] = entry["typography"]
    if "header_assets" in entry:
        record["targets"][target]["header_assets"] = entry["header_assets"]
    if "design" in entry and record["targets"][target]["status"] == CAPTURED:
        record["targets"][target]["design"] = entry["design"]
        if "design_samples" in entry:
            record["targets"][target]["design_samples"] = entry["design_samples"]
    return [target]


def _navigation_samples(entry: dict, given: dict, canvas) -> list[dict]:
    boxes = framing.parse_regions(json.dumps([box for box in given.values() if box is not None]), canvas.size, "--design")
    measured = {tuple(item["box"]) for item in example_choices.candidates({**entry, "design_samples": []})}
    samples = []
    for box in boxes:
        if box in measured:
            continue
        parent = next((item["box"] for item in example_choices.elements(entry) if _within(box, item["box"])), None)
        if parent is None:
            raise ProjectError(f"--design: navigation sample {list(box)} must lie within a current navigation element; use measure to check its bounds")
        samples.append({"box": list(box), "parent": parent, **elements.look(canvas, box)})
    return samples


def _captured(file: str | None, detail: dict) -> dict:
    return {"status": CAPTURED, **({"file": file} if file else {}), **detail, "at": _now()}


def _reset(stage: Path, record: dict, steps: tuple[str, ...]) -> None:
    if "layers" in steps:
        record.pop("text_layout", None)
        _discard(stage, example_layout.OVERLAY_FILE, *example_navigation.FILES)
        record.pop("layers_run", None)
        record.pop("warnings", None)
        record.pop("resolved_warnings", None)
        record.pop("warning_details", None)
    for name, target in targets().items():
        if target["step"] in steps:
            for asset in record["targets"][name].get("header_assets", {}):
                _discard(stage, asset)
            file = record["targets"][name].get("file")
            if file:
                _discard(stage, file)
            record["targets"][name] = {"status": PENDING}


def _discard(stage: Path, *names: str) -> None:
    for name in names:
        path = stage / name
        try:
            if path.exists():
                path.unlink()
        except OSError as e:
            raise ProjectError(f"{path}: could not discard image: {e}") from None


def _canvas_image(stage: Path):
    generation = _generation(stage)
    if generation and generation["action"] == "canvas":
        _require_generation(stage)
    path = stage / constants.CANVAS_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `canvas` step first")
    return framing.load(path)


def _background_image(stage: Path):
    path = stage / constants.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `background` step first")
    return framing.load(path)


def _write(stage: Path, record: dict) -> None:
    path = stage / STAGE_FILE
    try:
        storage.atomic_text(path, json.dumps(record, indent=1) + "\n")
    except OSError as e:
        raise ProjectError(f"{path}: could not write image stage: {e}") from None


def _generation(stage: Path) -> dict | None:
    path = stage / GENERATION_FILE
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: invalid image generation record: {e}") from None
    if not isinstance(record, dict) or record.get("action") not in ("canvas", "background", "layers", "render"):
        raise ProjectError(f"{path}: invalid image generation action")
    box = record.get("box")
    if box is not None and (not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box)):
        raise ProjectError(f"{path}: invalid image generation box")
    colour = record.get("colour")
    if colour is not None:
        if record["action"] != "background":
            raise ProjectError(f"{path}: a chosen colour requires background generation")
        shades.parse_colour(colour)
    surfaces = record.get("surfaces", [])
    if not isinstance(surfaces, list) or (surfaces and record["action"] != "background"):
        raise ProjectError(f"{path}: chosen surfaces require background generation")
    for surface in surfaces:
        margins.parse_surface(surface)
    radius = record.get("radius")
    if radius is not None:
        if record["action"] != "canvas" or box is None:
            raise ProjectError(f"{path}: a chosen radius requires a canvas box")
        framing.validate_radius(radius, (box[2] - box[0], box[3] - box[1]))
    return record


def _surface_argument(surface: dict) -> str:
    return json.dumps(surface, separators=(",", ":"))


def _generation_retry(record: dict) -> str:
    if record["action"] == "canvas":
        return (
            "canvas"
            + (" --box " + ",".join(str(value) for value in record["box"]) if record.get("box") else "")
            + (f" --radius {record['radius']}" if record.get("radius") is not None else "")
        )
    if record["action"] == "background":
        return (
            "background"
            + (f" --colour '{record['colour']}'" if record.get("colour") else "")
            + "".join(f" --surface {shlex.quote(surface)}" for surface in record.get("surfaces", []))
        )
    return "render"


def _require_generation(stage: Path, semantic: bool = False) -> None:
    record = _generation(stage)
    if record and not (semantic and record["action"] in ("layers", "render")):
        raise ProjectError(f"image generation is incomplete: run `example <example> {_generation_retry(record)}` before using or reviewing these outputs")


def _begin_generation(
    stage: Path,
    record: dict,
    action: str,
    box: list[int] | None = None,
    colour: str | None = None,
    surfaces: list[str] | None = None,
    radius: int | None = None,
) -> None:
    path = stage / GENERATION_FILE
    generation = {"action": action, "started_utc": _now(), **({"box": box} if box is not None else {})}
    if colour is not None:
        generation["colour"] = colour
    if surfaces:
        generation["surfaces"] = surfaces
    if radius is not None:
        generation["radius"] = radius
    try:
        storage.atomic_json(path, generation)
    except OSError as e:
        raise ProjectError(f"{path}: could not record incomplete generation: {e}") from None
    record.pop(REVIEWED, None)
    record.pop("text_layout", None)
    _write(stage, record)


def _finish_generation(stage: Path) -> None:
    path = stage / GENERATION_FILE
    try:
        path.unlink()
    except OSError as e:
        raise ProjectError(f"{path}: could not finish image generation: {e}") from None


def _publish_png(image, path: Path, kind: str) -> None:
    try:
        buffer = BytesIO()
        image.save(buffer, "PNG")
        storage.atomic_write(path, buffer.getvalue())
    except OSError as e:
        raise ProjectError(f"{path}: could not write {kind}: {e}") from None


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
