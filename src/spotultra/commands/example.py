import json
from pathlib import Path

import yaml

from .. import config
from ..core import catalog, design
from ..errors import ProjectError

TEXT_DIR = "example"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
STAGE_FILE = "stage.json"
ACTIONS = ("canvas", "background", "layers")
NONE = "none"


def run(template: str | None, example: str | None, action: str | None, file: str | None, box: str | None, layer: str | None):
    if template is None:
        return (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()
    root = catalog.resolve(None, Path.cwd())
    folder = catalog.locate_report_template(root, template)
    name = catalog.template_record(folder)["name"]
    if file:
        added = catalog.add_example(folder, file)
        return {"template": name, **state(folder, added["example"])}
    if example is None:
        listed = catalog.examples(folder)
        if not listed:
            return {"template": name, "examples": [], "next": _next("no_examples", name, "", "")}
        return {"template": name, "examples": [state(folder, e["example"]) for e in listed]}
    entry = _entry(folder, example)
    if action is None:
        return {"template": name, **state(folder, entry["example"])}
    stage = catalog.example_stage(folder, entry["example"])
    stage.mkdir(parents=True, exist_ok=True)
    raw = catalog.example_raw(folder, entry)
    if action == "canvas":
        result = _canvas(raw, stage, box)
    elif action == "background":
        result = _background(stage)
    else:
        result = _layers(stage, layer, box)
    return {"template": name, **result, **state(folder, entry["example"])}


def state(folder: Path, example: str) -> dict:
    entry = _entry(folder, example)
    stage = catalog.example_stage(folder, example)
    canvas = (stage / design.CANVAS_FILE).is_file()
    back = (stage / design.BACKGROUND_FILE).is_file()
    layers = [name for name in design.LAYERS if (stage / f"canvas-{name}.png").is_file()]
    key = "no_canvas" if not canvas else "no_background" if not back else "no_layers" if not layers else "staged"
    name = catalog.template_record(folder)["name"]
    return {
        **entry,
        "stage": str(stage),
        "canvas": canvas,
        "background": back,
        "layers": layers,
        "next": _next(key, name, example, str(stage)),
    }


def _entry(folder: Path, example: str) -> dict:
    listed = catalog.examples(folder)
    found = [e for e in listed if e["example"] == example or e["example"].startswith(example)]
    if len(found) != 1:
        known = ", ".join(e["example"] for e in listed) or "none"
        raise ProjectError(f"no example {example!r} in template {folder.name}; known: {known}")
    return found[0]


def _next(key: str, template: str, example: str, stage: str) -> str:
    texts = yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}
    return str(texts[key]).format(template=template, example=example, stage=stage)


def _canvas(raw: Path, stage: Path, box: str | None) -> dict:
    image = design.load(raw)
    chosen = design.parse_box(box, image.size) if box else design.canvas_box(image)
    design.crop(image, chosen).save(stage / design.CANVAS_FILE, "PNG")
    record = _stage(stage)
    record["canvas"] = {"box": list(chosen), "raw_size": list(image.size), "chosen": bool(box)}
    for key in ("background", "layers"):
        record.pop(key, None)
    _discard(stage, design.BACKGROUND_FILE, *(f"canvas-{name}.png" for name in design.LAYERS))
    _write_stage(stage, record)
    return {"wrote": design.CANVAS_FILE, "box": list(chosen)}


def _background(stage: Path) -> dict:
    canvas = _canvas_image(stage)
    image, finding = design.background(canvas)
    image.save(stage / design.BACKGROUND_FILE, "PNG")
    record = _stage(stage)
    record["background"] = finding
    record.pop("layers", None)
    _discard(stage, *(f"canvas-{name}.png" for name in design.LAYERS))
    _write_stage(stage, record)
    return {"wrote": design.BACKGROUND_FILE, **finding}


def _layers(stage: Path, layer: str | None, box: str | None) -> dict:
    canvas = _canvas_image(stage)
    path = stage / design.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `background` step first")
    back = design.load(path)
    record = _stage(stage)
    boxes = {k: tuple(v) if v else None for k, v in (record.get("layers") or {}).items()}
    if layer or box:
        if layer not in design.LAYERS or not box:
            raise ProjectError(
                f"rerun one layer with `--layer <{'|'.join(design.LAYERS)}> --box left,top,right,bottom`, or `--box none` for a layer the image does not have"
            )
        boxes[layer] = None if box.strip().lower() == NONE else design.parse_box(box, canvas.size)
        chosen = [layer]
    else:
        boxes = design.layer_boxes(canvas, back)
        chosen = list(design.LAYERS)
    wrote = []
    for name in chosen:
        target = stage / f"canvas-{name}.png"
        if boxes.get(name):
            design.cut(canvas, back, boxes[name]).save(target, "PNG")
            wrote.append(target.name)
        elif target.exists():
            target.unlink()
    record["layers"] = {name: list(b) if b else None for name, b in boxes.items()}
    _write_stage(stage, record)
    return {"wrote": wrote, "boxes": record["layers"]}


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


def _stage(stage: Path) -> dict:
    path = stage / STAGE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except ValueError as e:
        raise ProjectError(f"{path}: invalid JSON: {e}") from None
    return data if isinstance(data, dict) else {}


def _write_stage(stage: Path, record: dict) -> None:
    (stage / STAGE_FILE).write_text(json.dumps(record, indent=1) + "\n")
