import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .. import config
from ..core import catalog, design
from ..errors import ProjectError

TEXT_DIR = "example"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
TARGETS_FILE = "targets.yaml"
STAGE_FILE = "stage.json"
ACTIONS = ("canvas", "background", "layers", "review", "measure")
LOOK_DIR = "_look"
REVIEWED = "reviewed_utc"
NONE = "none"
PENDING, CAPTURED, ABSENT = "pending", "captured", "absent"


def run(
    example: str | None,
    action: str | None,
    file: str | None,
    box: str | None,
    layer: str | None,
    steps: bool = False,
    drop: str | None = None,
    keep: str | None = None,
    exclude: str | None = None,
    crop: bool = False,
    raw_image: bool = False,
    row: int | None = None,
    column: int | None = None,
    add: str | None = None,
):
    if steps:
        return (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()
    root = catalog.resolve(None, Path.cwd())
    if file:
        added = catalog.add_example(root, file)
        return state(root, added["example"])
    if example is None:
        listed = catalog.examples(root)
        if not listed:
            return {"examples": [], "next": _next("no_examples", "", "")}
        return {"examples": [state(root, e["example"]) for e in listed]}
    entry = _entry(root, example)
    if action is None:
        return state(root, entry["example"])
    stage = catalog.example_stage(root, entry["example"])
    stage.mkdir(parents=True, exist_ok=True)
    raw = catalog.example_raw(root, entry)
    if action == "measure":
        return _measure(raw, stage, box, crop, raw_image, row, column)
    if action == "review":
        result = _review(stage)
    elif action == "canvas":
        result = _canvas(raw, stage, box)
    elif action == "background":
        result = _background(stage)
    else:
        result = _layers(stage, layer, box, drop, keep, exclude, add)
    return {**result, **state(root, entry["example"])}


def targets() -> dict:
    data = yaml.safe_load((config.data_root() / TEXT_DIR / TARGETS_FILE).read_text()) or {}
    for name, target in data.items():
        if target.get("step") not in ACTIONS or (target["step"] == "layers" and target.get("layer") not in design.LAYERS):
            raise ProjectError(f"{TARGETS_FILE}: target {name} names a step or layer the writer does not have")
    return data


def state(root: Path, example: str) -> dict:
    entry = _entry(root, example)
    stage = catalog.example_stage(root, example)
    record = manifest(stage)
    status = {name: target["status"] for name, target in record["targets"].items()}
    by_step = {step: [n for n, t in targets().items() if t["step"] == step] for step in ACTIONS}
    pending = [n for n, s in status.items() if s == PENDING]
    key = "staged" if record.get(REVIEWED) else "review"
    for step, names in by_step.items():
        if any(n in pending for n in names):
            key = ("unfound" if record["panels"] == [] else "unconfirmed") if step == "layers" and record.get("panels") is not None else f"no_{step}"
            break
    return {
        **entry,
        "stage": str(stage),
        "targets": status,
        "captured": [n for n, s in status.items() if s == CAPTURED],
        "absent": [n for n, s in status.items() if s == ABSENT],
        "pending": pending,
        "reviewed": record.get(REVIEWED),
        "next": _next(key, example, str(stage), pending),
    }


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


def _next(key: str, example: str, stage: str, pending: list[str] | None = None) -> str:
    texts = yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}
    return str(texts[key]).format(example=example, stage=stage, pending=", ".join(pending or []))


def _measure(raw: Path, stage: Path, box: str | None, crop: bool, raw_image: bool, row: int | None, column: int | None) -> dict:
    canvas_path = stage / design.CANVAS_FILE
    on_raw = raw_image or not canvas_path.is_file()
    image = design.load(raw if on_raw else canvas_path)
    back_path = stage / design.BACKGROUND_FILE
    back = design.load(back_path) if not on_raw and back_path.is_file() else None
    out: dict = {"image": "raw" if on_raw else design.CANVAS_FILE, "size": list(image.size)}
    if row is not None and column is not None:
        raise ProjectError("measure: --row or --column, not both")
    if row is not None or column is not None:
        bounds = design.parse_box(box, image.size) if box else (0, 0, *image.size)
        return {**out, "line": design.line(image, row, column, bounds)}
    if box:
        chosen = design.parse_box(box, image.size)
        out["region"] = design.region(image, back, chosen)
        if crop:
            home = stage / LOOK_DIR
            home.mkdir(parents=True, exist_ok=True)
            path = home / f"{'raw' if on_raw else 'canvas'}-{'-'.join(str(v) for v in chosen)}.png"
            design.look(image, chosen).save(path, "PNG")
            out["look"] = str(path)
        return out
    if on_raw:
        chosen_box, colour = design.canvas_choice(image)
        out["frame"] = design.frame(image, chosen_box)
        out["canvas_box"] = list(chosen_box)
        out["canvas_colour"] = design.hex_colour(colour)
        return out
    finding = manifest(stage)["targets"]["canvas-background"]
    out["canvas_colour"] = finding.get("colour") or design.hex_colour(design.canvas_colour(image, (0, 0, *image.size)))
    if back is not None:
        layers, panels, warnings = design.assign(image, back, finding)
        out["panels"] = [{"id": f"p{i + 1}", "found": p["found"], **design.region(image, back, p["box"])} for i, p in enumerate(panels)]
        out["proposed"] = {f"canvas-{name}": [list(b) for b in boxes] for name, boxes in layers.items()}
        out["warnings"] = warnings
    else:
        out["note"] = "run the background step for panels and content shares"
    return out


def _review(stage: Path) -> dict:
    record = manifest(stage)
    pending = [name for name, target in record["targets"].items() if target["status"] == PENDING]
    if pending:
        raise ProjectError(f"review comes last: {', '.join(pending)} still pending; set each with --box or mark it absent with --box none")
    record[REVIEWED] = _now()
    _write(stage, record)
    return {"reviewed": record[REVIEWED]}


def _canvas(raw: Path, stage: Path, box: str | None) -> dict:
    image = design.load(raw)
    chosen = design.parse_box(box, image.size) if box else design.canvas_box(image)
    design.crop(image, chosen).save(stage / design.CANVAS_FILE, "PNG")
    record = manifest(stage)
    record.pop(REVIEWED, None)
    _reset(stage, record, ("background", "layers"))
    record["targets"]["canvas-content"] = _captured(design.CANVAS_FILE, {"box": list(chosen), "raw_size": list(image.size), "chosen": bool(box)})
    _write(stage, record)
    return {"wrote": design.CANVAS_FILE, "box": list(chosen)}


def _background(stage: Path) -> dict:
    canvas = _canvas_image(stage)
    image, finding = design.background(canvas)
    image.save(stage / design.BACKGROUND_FILE, "PNG")
    record = manifest(stage)
    record.pop(REVIEWED, None)
    _reset(stage, record, ("layers",))
    record["targets"]["canvas-background"] = _captured(design.BACKGROUND_FILE, finding)
    _write(stage, record)
    return {"wrote": design.BACKGROUND_FILE, **finding}


def _layers(stage: Path, layer: str | None, box: str | None, drop: str | None, keep: str | None, exclude: str | None, add: str | None) -> dict:
    canvas = _canvas_image(stage)
    path = stage / design.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `background` step first")
    back = design.load(path)
    record = manifest(stage)
    record.pop(REVIEWED, None)
    by_layer = {t["layer"]: name for name, t in targets().items() if t["step"] == "layers"}
    edits = [name for name, value in (("box", box), ("add", add), ("drop", drop), ("keep", keep), ("exclude", exclude)) if value]
    layer = layer.removeprefix("canvas-") if layer else layer
    if layer or edits:
        if layer not in by_layer or len(edits) != 1:
            raise ProjectError(
                f"refine one layer: `--layer <{'|'.join(by_layer)}>` with one of `--box left,top,right,bottom` (or `--box none`), "
                "`--add left,top,right,bottom`, `--drop <panel>`, `--keep <panel>` or `--exclude left,top,right,bottom`"
            )
        touched = _refine(record, by_layer[layer], edits[0], box or add or drop or keep or exclude, canvas.size)
    else:
        layers, panels, warnings = design.assign(canvas, back, record["targets"]["canvas-background"])
        record["panels"] = [{"id": f"p{i + 1}", "box": list(p["box"]), "found": p["found"]} for i, p in enumerate(panels)]
        record["warnings"] = warnings
        for name, regions in layers.items():
            record["targets"][by_layer[name]] = _layer_entry(regions, [], False) if regions else {"status": PENDING, "found": "none"}
        touched = list(by_layer.values())
    wrote = []
    for target in touched:
        entry = record["targets"][target]
        file = f"{target}.png"
        if entry["status"] == CAPTURED:
            regions = [tuple(r) for r in entry["regions"]]
            excludes = [tuple(r) for r in entry.get("excludes", [])]
            design.render(canvas, back, regions, excludes).save(stage / file, "PNG")
            entry["file"] = file
            wrote.append(file)
        else:
            _discard(stage, file)
    _write(stage, record)
    regions = {t: ABSENT if record["targets"][t]["status"] == ABSENT else record["targets"][t].get("regions") for t in by_layer.values()}
    excludes = {t: record["targets"][t].get("excludes", []) for t in by_layer.values() if record["targets"][t].get("excludes")}
    return {"wrote": wrote, "panels": record.get("panels", []), "regions": regions, "excludes": excludes, "warnings": record.get("warnings", [])}


def _layer_entry(regions: list, excludes: list, chosen: bool) -> dict:
    if not regions:
        return {"status": ABSENT, "chosen": chosen, "at": _now()}
    return _captured(None, {"regions": [list(r) for r in regions], "excludes": [list(r) for r in excludes], "chosen": chosen})


def _refine(record: dict, target: str, edit: str, value: str, size: tuple[int, int]) -> list[str]:
    entry = record["targets"][target]
    regions = [tuple(r) for r in entry.get("regions", [])]
    excludes = [tuple(r) for r in entry.get("excludes", [])]
    touched = [target]
    if edit == "box":
        regions, excludes = ([] if value.strip().lower() == NONE else [design.parse_box(value, size)]), []
    elif edit == "add":
        added = design.parse_box(value, size)
        if added not in regions:
            regions.append(added)
    elif edit == "exclude":
        excludes.append(design.parse_box(value, size))
    else:
        panel = next((p for p in record.get("panels", []) if p["id"] == value.strip()), None)
        if panel is None:
            known = ", ".join(p["id"] for p in record.get("panels", [])) or "none; run `layers` first"
            raise ProjectError(f"no panel {value!r} in this example's stage; the panels are {known}")
        box = tuple(panel["box"])
        if edit == "drop":
            if box not in regions:
                raise ProjectError(f"panel {value} is not in {target}; its regions are {entry.get('regions') or 'none'}")
            regions.remove(box)
        else:
            for other, other_entry in record["targets"].items():
                others = [tuple(r) for r in other_entry.get("regions", [])]
                if other != target and box in others:
                    others.remove(box)
                    record["targets"][other] = _layer_entry(others, [tuple(r) for r in other_entry.get("excludes", [])], True)
                    touched.append(other)
            if box not in regions:
                regions.append(box)
    record["targets"][target] = _layer_entry(regions, excludes, True)
    return touched


def _captured(file: str | None, detail: dict) -> dict:
    return {"status": CAPTURED, **({"file": file} if file else {}), **detail, "at": _now()}


def _reset(stage: Path, record: dict, steps: tuple[str, ...]) -> None:
    for name, target in targets().items():
        if target["step"] in steps:
            file = record["targets"][name].get("file")
            if file:
                _discard(stage, file)
            record["targets"][name] = {"status": PENDING}


def _discard(stage: Path, *names: str) -> None:
    for name in names:
        path = stage / name
        if path.exists():
            path.unlink()


def _canvas_image(stage: Path):
    path = stage / design.CANVAS_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `canvas` step first")
    return design.load(path)


def _write(stage: Path, record: dict) -> None:
    (stage / STAGE_FILE).write_text(json.dumps(record, indent=1) + "\n")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
