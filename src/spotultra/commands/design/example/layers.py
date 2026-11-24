import hashlib
from pathlib import Path

from PIL import Image

from .... import config, datafiles
from ....core import visual_vocabulary
from ....core.catalog import logos as catalog_logos
from ....core.catalog import roots as catalog_roots
from ....core.design import constants, elements, rendering
from ....core.report import slots
from ....errors import ProjectError
from . import choices, cutouts, layout, navigation, refine, staging, transaction, warning
from .controls import checks as control_checks
from .controls import styles as control_styles
from .figures import checks as figure_checks
from .figures import styles as figure_styles
from .headers import checks as header_checks
from .headers import styles as header_styles
from .slicers import checks as slicer_checks
from .slicers import styles as slicer_styles
from .visuals import checks as visual_checks
from .visuals import styles as visual_styles

NAVIGATION_TARGET = constants.NAVIGATION_TARGET


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["layers"]


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def run(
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
    records = _records()
    stage_keys, keys = records["stage"], records["target"]
    transaction.require(stage)
    canvas = transaction.canvas_image(stage)
    back = transaction.background_image(stage)
    record = staging.manifest(stage)
    record.pop(staging.REVIEWED, None)
    specs = staging.targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == records["actions"]["layers"]}
    given, edits, layer = _requested(layer, by_layer, box, add, exclude, regions, chosen_elements, names, typography, design, palette)
    touched = _touched(stage, record, specs, by_layer, layer, edits, given, canvas, back, context, design, stage_keys, keys)
    transaction.begin(stage, record, records["actions"]["layers"])
    wrote = render_files(stage, canvas, back, record, touched, specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(warning.projection(record))
    staging.write(stage, record)
    transaction.finish(stage)
    return _layer_result(record, by_layer, wrote, canvas.size)


def _requested(layer, by_layer, box, add, exclude, regions, chosen_elements, names, typography, design, palette) -> tuple:
    given = {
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
    edits = [name for name, value in given.items() if value is not None]
    layer = {name: short for short, name in by_layer.items()}.get(layer, layer) if layer else layer
    return given, edits, layer


def _touched(stage, record, specs, by_layer, layer, edits, given, canvas, back, context, design, stage_keys, keys) -> list:
    if layer or edits:
        if layer not in by_layer or len(edits) != 1:
            raise ProjectError(_messages()["refine_one"].format(layers="|".join(by_layer)))
        record.setdefault(stage_keys["layers_run"], config.now())
        target = by_layer[layer]
        touched = refine.apply(
            record,
            target,
            specs[target],
            edits[0],
            given[edits[0]],
            canvas,
            context.modes,
            context.registry,
            context.authoring,
        )
    else:
        record[stage_keys["layers_run"]] = config.now()
        for target in by_layer.values():
            for name in record[stage_keys["targets"]][target].get(keys["header_assets"], {}):
                staging.discard(stage, name)
            record[stage_keys["targets"]][target] = {keys["status"]: staging.PENDING}
        touched = list(by_layer.values())
    if design and layer == specs[NAVIGATION_TARGET]["layer"]:
        reviewed = record[stage_keys["targets"]][by_layer[layer]].get(keys["design"])
        if navigation.detailed(reviewed):
            navigation.assets(reviewed, back)
    for target in cutouts.derived_excludes(record, specs):
        if target not in touched:
            touched.append(target)
    return touched


def render(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    records = _records()
    targets, status = records["stage"]["targets"], records["target"]["status"]
    recovering = transaction.pending(stage) is not None
    transaction.require(stage, semantic=True)
    canvas = transaction.canvas_image(stage)
    back = transaction.background_image(stage)
    record = staging.manifest(stage)
    specs = staging.targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == records["actions"]["layers"]}
    if not recovering and not any(record[targets][name][status] == staging.CAPTURED for name in by_layer.values()):
        raise ProjectError(_messages()["no_captured"])
    cutouts.derived_excludes(record, specs)
    transaction.begin(stage, record, records["actions"]["render"])
    wrote = render_files(stage, canvas, back, record, list(by_layer.values()), specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(warning.projection(record))
    staging.write(stage, record)
    transaction.finish(stage)
    return {records["result"]["geometry_source"]: records["geometry_sources"]["stored_regions"], **_layer_result(record, by_layer, wrote, canvas.size)}


def _stage_text_layout(stage: Path, canvas, record: dict, specs: dict) -> list[str]:
    records, messages = _records(), _messages()
    layout_keys = records["text_layout"]
    resolved = layout.resolve(record, specs)
    wrote = []
    if resolved[layout_keys["file"]]:
        rooms = {
            messages["room_label"].format(layer=specs[target]["layer"], role=role): room
            for target, named in resolved[layout_keys["rooms"]].items()
            for role, room in named.items()
        }
        staging.publish_png(rendering.text_layout(canvas, rooms), stage / layout.OVERLAY_FILE, messages["text_layout_image"])
        wrote.append(layout.OVERLAY_FILE)
    else:
        staging.discard(stage, layout.OVERLAY_FILE)
    record[records["stage"]["text_layout"]] = resolved
    return wrote


def render_files(stage: Path, canvas, back, record: dict, touched: list[str], specs: dict, context: visual_vocabulary.DesignCatalog) -> list[str]:
    records, messages = _records(), _messages()
    keys, designs, sample_keys = records["target"], records["designs"], records["design_sample"]
    element_box, items_key = records["element"]["box"], records["element_group"]["items"]
    wrote = []
    record[records["stage"]["canvas_size"]] = list(canvas.size)
    for target in touched:
        entry = record[records["stage"]["targets"]][target]
        file = specs[target]["file"]
        if entry[keys["status"]] == staging.CAPTURED:
            regions = [tuple(r) for r in entry[keys["regions"]]]
            excludes = [tuple(r) for r in cutouts.visible_excludes(entry)]
            layer = rendering.render(canvas, regions, excludes)
            staging.publish_png(layer, stage / file, messages["layer_image"])
            entry[keys["elements"]] = _layer_elements(canvas, back, layer, regions, entry.get(keys["elements"], []), specs[target])
            _prune_records(canvas, entry, keys, element_box, items_key, sample_keys)
            if keys["design"] in entry:
                _design_styles(stage, entry, layer, specs, target, context, keys, designs, messages)
            if specs[target].get("design") == designs["navigation"]:
                _navigation_views(stage, entry, canvas, back, wrote)
            entry[keys["file"]] = file
            entry[keys["mode"]] = "RGBA"
            entry[keys["size"]] = list(canvas.size)
            entry[keys["rendered_utc"]] = config.now()
            wrote.append(file)
        else:
            for name in entry.pop(keys["header_assets"], {}):
                staging.discard(stage, name)
            if specs[target].get("design") == designs["navigation"]:
                _navigation_views(stage, entry, canvas, back, wrote)
            staging.discard(stage, file)
    return wrote


def _prune_records(canvas, entry, keys, element_box, items_key, sample_keys) -> None:
    if keys["names"] in entry:
        boxes = [element[element_box] for item in entry[keys["elements"]] for element in item[items_key]]
        entry[keys["names"]] = {label: box for label, box in entry[keys["names"]].items() if box is None or box in boxes}
    if keys["typography"] in entry:
        entry[keys["typography"]] = {label: style for label, style in entry[keys["typography"]].items() if entry.get(keys["names"], {}).get(label) is not None}
    if keys["design_samples"] in entry:
        entry[keys["design_samples"]] = [
            {
                sample_keys["box"]: sample[sample_keys["box"]],
                sample_keys["parent"]: sample[sample_keys["parent"]],
                **elements.look(canvas, tuple(sample[sample_keys["box"]])),
            }
            for sample in choices.candidates(entry)
            if sample_keys["parent"] in sample
        ]


def _design_styles(stage, entry, layer, specs, target, context, keys, designs, messages) -> None:
    modes, registry, authoring = context.modes, context.registry, context.authoring
    kind = specs[target].get("design")
    images = {}
    try:
        entry[keys["design"]] = choices.validate(entry, kind, entry[keys["design"]], modes, registry, authoring)
        if kind == designs["header"]:
            with Image.open(catalog_logos.default_logo(catalog_roots.catalog_root())) as default:
                images = header_styles.assets(entry, layer, default.convert("RGBA"))
            entry[keys["header_visuals"]] = header_styles.materialize(entry, layer)
            entry[keys["header_visuals_source"]] = header_checks.fingerprint(entry)
        elif kind == designs["figure"]:
            entry[keys["figure_styles"]] = figure_styles.materialize(entry, layer)
            entry[keys["figure_styles_source"]] = figure_checks.fingerprint(entry)
        elif kind == designs["control"]:
            entry[keys["control_visuals"]] = control_styles.materialize(entry, layer)
            entry[keys["control_visuals_source"]] = control_checks.fingerprint(entry)
        elif kind == designs["slicer"]:
            entry[keys["slicer_styles"]] = slicer_styles.materialize(entry, layer, modes)
            entry[keys["slicer_styles_source"]] = slicer_checks.fingerprint(entry)
        elif kind == designs["visual"]:
            entry[keys["visual_styles"]] = visual_styles.materialize(entry, layer, registry, authoring)
            entry[keys["visual_styles_source"]] = visual_checks.fingerprint(entry, registry, authoring)
    except ProjectError:
        _drop_design(stage, entry, keys)
    else:
        if kind == designs["header"]:
            for name, image in images.items():
                staging.publish_png(image, stage / name, messages["header_asset"])
            for name in set(entry.get(keys["header_assets"], {})) - set(images):
                staging.discard(stage, name)
            entry[keys["header_assets"]] = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in images}


def _drop_design(stage, entry, keys) -> None:
    entry.pop(keys["design"])
    for name in entry.pop(keys["header_assets"], {}):
        staging.discard(stage, name)
    entry.pop(keys["header_visuals"], None)
    entry.pop(keys["header_visuals_source"], None)
    entry.pop(keys["figure_styles"], None)
    entry.pop(keys["figure_styles_source"], None)
    entry.pop(keys["control_visuals"], None)
    entry.pop(keys["control_visuals_source"], None)
    entry.pop(keys["slicer_styles"], None)
    entry.pop(keys["slicer_styles_source"], None)
    entry.pop(keys["visual_styles"], None)
    entry.pop(keys["visual_styles_source"], None)


def _navigation_views(stage: Path, entry: dict, canvas, background, wrote: list[str]) -> None:
    keys = _records()["target"]
    if entry.get(keys["status"]) == staging.CAPTURED:
        entry[keys["navigation_bounds"]] = navigation.measured_bounds(entry, background)
    design = entry.get(keys["design"])
    files = navigation.preview_images(design, canvas, background) if navigation.detailed(design) else {}
    hashes = {}
    for name in navigation.FILES:
        if name in files:
            path = stage / name
            staging.publish_png(files[name], path, _messages()["navigation_review"])
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            wrote.append(name)
        else:
            staging.discard(stage, name)
    if hashes:
        entry[keys["navigation_files"]] = hashes
        entry[keys["navigation_source"]] = navigation.digest(design)
    else:
        entry.pop(keys["navigation_files"], None)
        entry.pop(keys["navigation_source"], None)


def _layer_result(record: dict, by_layer: dict, wrote: list[str], size: tuple[int, int]) -> dict:
    records = _records()
    stage_keys, keys, result = records["stage"], records["target"], records["result"]
    targets = stage_keys["targets"]
    selected = list(by_layer.values())
    regions = {t: staging.ABSENT if record[targets][t][keys["status"]] == staging.ABSENT else record[targets][t].get(keys["regions"]) for t in selected}
    excludes = {t: record[targets][t].get(keys["excludes"], []) for t in selected if record[targets][t].get(keys["excludes"])}
    found = {t: record[targets][t][keys["elements"]] for t in selected if record[targets][t].get(keys["elements"])}
    named = {t: record[targets][t][keys["names"]] for t in selected if keys["names"] in record[targets][t]}
    typography = {t: record[targets][t][keys["typography"]] for t in selected if keys["typography"] in record[targets][t]}
    design = {t: record[targets][t][keys["design"]] for t in selected if keys["design"] in record[targets][t]}
    children = {key: {t: record[targets][t][key] for t in selected if record[targets][t].get(key)} for key in staging.CHILD_EXCLUDES.values()}
    return {
        result["wrote"]: wrote,
        result["canvas_size"]: list(size),
        result["mode"]: "RGBA",
        result["targets"]: {t: record[targets][t][keys["status"]] for t in selected},
        result["regions"]: regions,
        result["excludes"]: excludes,
        result["elements"]: found,
        result["names"]: named,
        result["typography"]: typography,
        result["design"]: design,
        result["text_layout"]: record.get(stage_keys["text_layout"]),
        **children,
        result["warnings"]: record.get(stage_keys["warnings"], []),
        result["warning_details"]: record.get(stage_keys["warning_details"], []),
    }


def _layer_elements(canvas, back, layer, regions: list, held: list, spec: dict) -> list[dict]:
    records = _records()
    group, element_box = records["element_group"], records["element"]["box"]
    chosen = {tuple(item[group["region"]]): item for item in held if item.get(group["chosen"])}
    found = []
    for region in regions:
        if region in chosen:
            record = {group["region"]: list(region), group["chosen"]: True}
            boxes = [tuple(element[element_box]) for element in chosen[region][group["items"]]]
        else:
            measured = elements.measured(canvas, back, layer, region)
            record = {group["region"]: list(region), group["chosen"]: False, group["backing"]: measured["backing"], group["found"]: measured["found"]}
            boxes = slots.reading_order([tuple(box) for box in measured["boxes"]])
        found.append({**record, group["items"]: [_element(canvas, layer, box, spec) for box in boxes]})
    return found


def _element(canvas, layer, box, spec: dict) -> dict:
    keys = _records()["element"]
    found = {keys["box"]: list(box), **elements.look(canvas, box)}
    if spec.get("marks"):
        found[keys["marks"]] = elements.marks(canvas, layer, box)
    if spec.get("parts"):
        inner = slots.reading_order([tuple(part) for part in elements.parts(canvas, layer, box)])
        found[keys["parts"]] = [{keys["box"]: list(part), **elements.look(canvas, part)} for part in inner]
    return found
