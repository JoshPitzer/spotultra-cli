import hashlib
from pathlib import Path

from PIL import Image

from ....core import visual_vocabulary
from ....core.catalog import logos as catalog_logos
from ....core.catalog import roots as catalog_roots
from ....core.design import elements, rendering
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
    transaction.require(stage)
    canvas = transaction.canvas_image(stage)
    back = transaction.background_image(stage)
    record = staging.manifest(stage)
    record.pop(staging.REVIEWED, None)
    specs = staging.targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == "layers"}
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
    layer = layer.removeprefix("canvas-") if layer else layer
    if layer or edits:
        if layer not in by_layer or len(edits) != 1:
            raise ProjectError(
                f"refine one layer: `--layer <{'|'.join(by_layer)}>` with one of `--box left,top,right,bottom` (or `--box none`), "
                "`--regions '[[left,top,right,bottom],...]'`, `--add left,top,right,bottom`, `--exclude left,top,right,bottom`, "
                "`--elements '[[left,top,right,bottom],...]'`, `--names '{\"<name>\": [left,top,right,bottom], ...}'`, "
                "`--typography '<JSON>'`, `--design '<JSON>'` or `--palette '<JSON>'`"
            )
        record.setdefault("layers_run", staging.now())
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
        record["layers_run"] = staging.now()
        for target in by_layer.values():
            for name in record["targets"][target].get("header_assets", {}):
                staging.discard(stage, name)
            record["targets"][target] = {"status": staging.PENDING}
        touched = list(by_layer.values())
    if design and layer == "navigation":
        reviewed = record["targets"][by_layer[layer]].get("design")
        if navigation.detailed(reviewed):
            navigation.assets(reviewed, back)
    for target in cutouts.derived_excludes(record, specs):
        if target not in touched:
            touched.append(target)
    transaction.begin(stage, record, "layers")
    wrote = render_files(stage, canvas, back, record, touched, specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(warning.projection(record))
    staging.write(stage, record)
    transaction.finish(stage)
    return _layer_result(record, by_layer, wrote, canvas.size)


def render(stage: Path, context: visual_vocabulary.DesignCatalog) -> dict:
    recovering = transaction.pending(stage) is not None
    transaction.require(stage, semantic=True)
    canvas = transaction.canvas_image(stage)
    back = transaction.background_image(stage)
    record = staging.manifest(stage)
    specs = staging.targets()
    by_layer = {t["layer"]: name for name, t in specs.items() if t["step"] == "layers"}
    if not recovering and not any(record["targets"][name]["status"] == staging.CAPTURED for name in by_layer.values()):
        raise ProjectError("no captured layers to render: run `layers` first")
    cutouts.derived_excludes(record, specs)
    transaction.begin(stage, record, "render")
    wrote = render_files(stage, canvas, back, record, list(by_layer.values()), specs, context)
    wrote += _stage_text_layout(stage, canvas, record, specs)
    record.update(warning.projection(record))
    staging.write(stage, record)
    transaction.finish(stage)
    return {"geometry_source": "stored_regions", **_layer_result(record, by_layer, wrote, canvas.size)}


def _stage_text_layout(stage: Path, canvas, record: dict, specs: dict) -> list[str]:
    resolved = layout.resolve(record, specs)
    wrote = []
    if resolved["file"]:
        rooms = {f"{specs[target]['layer']}.{role}": room for target, named in resolved["rooms"].items() for role, room in named.items()}
        staging.publish_png(rendering.text_layout(canvas, rooms), stage / layout.OVERLAY_FILE, "text layout image")
        wrote.append(layout.OVERLAY_FILE)
    else:
        staging.discard(stage, layout.OVERLAY_FILE)
    record["text_layout"] = resolved
    return wrote


def render_files(stage: Path, canvas, back, record: dict, touched: list[str], specs: dict, context: visual_vocabulary.DesignCatalog) -> list[str]:
    wrote = []
    record["canvas_size"] = list(canvas.size)
    for target in touched:
        entry = record["targets"][target]
        file = f"{target}.png"
        if entry["status"] == staging.CAPTURED:
            regions = [tuple(r) for r in entry["regions"]]
            excludes = [tuple(r) for r in cutouts.visible_excludes(entry)]
            layer = rendering.render(canvas, regions, excludes)
            staging.publish_png(layer, stage / file, "layer image")
            entry["elements"] = _layer_elements(canvas, back, layer, regions, entry.get("elements", []), specs[target])
            if "names" in entry:
                boxes = [element["box"] for item in entry["elements"] for element in item["items"]]
                entry["names"] = {label: box for label, box in entry["names"].items() if box is None or box in boxes}
            if "typography" in entry:
                entry["typography"] = {label: style for label, style in entry["typography"].items() if entry.get("names", {}).get(label) is not None}
            if "design_samples" in entry:
                entry["design_samples"] = [
                    {"box": sample["box"], "parent": sample["parent"], **elements.look(canvas, tuple(sample["box"]))}
                    for sample in choices.candidates(entry)
                    if "parent" in sample
                ]
            if "design" in entry:
                modes, registry, authoring = context.modes, context.registry, context.authoring
                kind = specs[target].get("design")
                images = {}
                try:
                    entry["design"] = choices.validate(entry, kind, entry["design"], modes, registry, authoring)
                    if kind == "header":
                        with Image.open(catalog_logos.default_logo(catalog_roots.catalog_root())) as default:
                            images = header_styles.assets(entry, layer, default.convert("RGBA"))
                        entry["header_visuals"] = header_styles.materialize(entry, layer)
                        entry["header_visuals_source"] = header_checks.fingerprint(entry)
                    elif kind == "figure":
                        entry["figure_styles"] = figure_styles.materialize(entry, layer)
                        entry["figure_styles_source"] = figure_checks.fingerprint(entry)
                    elif kind == "control":
                        entry["control_visuals"] = control_styles.materialize(entry, layer)
                        entry["control_visuals_source"] = control_checks.fingerprint(entry)
                    elif kind == "slicer":
                        entry["slicer_styles"] = slicer_styles.materialize(entry, layer, modes)
                        entry["slicer_styles_source"] = slicer_checks.fingerprint(entry)
                    elif kind == "visual":
                        entry["visual_styles"] = visual_styles.materialize(entry, layer, registry, authoring)
                        entry["visual_styles_source"] = visual_checks.fingerprint(entry, registry, authoring)
                except ProjectError:
                    entry.pop("design")
                    for name in entry.pop("header_assets", {}):
                        staging.discard(stage, name)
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
                            staging.publish_png(image, stage / name, "header image asset")
                        for name in set(entry.get("header_assets", {})) - set(images):
                            staging.discard(stage, name)
                        entry["header_assets"] = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in images}
            if specs[target].get("design") == "navigation":
                _navigation_views(stage, entry, canvas, back, wrote)
            entry["file"] = file
            entry["mode"] = "RGBA"
            entry["size"] = list(canvas.size)
            entry["rendered_utc"] = staging.now()
            wrote.append(file)
        else:
            for name in entry.pop("header_assets", {}):
                staging.discard(stage, name)
            if specs[target].get("design") == "navigation":
                _navigation_views(stage, entry, canvas, back, wrote)
            staging.discard(stage, file)
    return wrote


def _navigation_views(stage: Path, entry: dict, canvas, background, wrote: list[str]) -> None:
    if entry.get("status") == staging.CAPTURED:
        entry["navigation_bounds"] = navigation.measured_bounds(entry, background)
    design = entry.get("design")
    files = navigation.preview_images(design, canvas, background) if navigation.detailed(design) else {}
    hashes = {}
    for name in navigation.FILES:
        if name in files:
            path = stage / name
            staging.publish_png(files[name], path, "navigation review")
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            wrote.append(name)
        else:
            staging.discard(stage, name)
    if hashes:
        entry["navigation_files"] = hashes
        entry["navigation_source"] = navigation.digest(design)
    else:
        entry.pop("navigation_files", None)
        entry.pop("navigation_source", None)


def _layer_result(record: dict, by_layer: dict, wrote: list[str], size: tuple[int, int]) -> dict:
    selected = list(by_layer.values())
    regions = {t: staging.ABSENT if record["targets"][t]["status"] == staging.ABSENT else record["targets"][t].get("regions") for t in selected}
    excludes = {t: record["targets"][t].get("excludes", []) for t in selected if record["targets"][t].get("excludes")}
    found = {t: record["targets"][t]["elements"] for t in selected if record["targets"][t].get("elements")}
    named = {t: record["targets"][t]["names"] for t in selected if "names" in record["targets"][t]}
    typography = {t: record["targets"][t]["typography"] for t in selected if "typography" in record["targets"][t]}
    design = {t: record["targets"][t]["design"] for t in selected if "design" in record["targets"][t]}
    children = {key: {t: record["targets"][t][key] for t in selected if record["targets"][t].get(key)} for key in staging.CHILD_EXCLUDES.values()}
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
        **children,
        "warnings": record.get("warnings", []),
        "warning_details": record.get("warning_details", []),
    }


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
