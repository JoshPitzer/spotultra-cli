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
ACTIONS = ("canvas", "background", "layers")
NONE = "none"
PENDING, CAPTURED, ABSENT = "pending", "captured", "absent"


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


def targets() -> dict:
    data = yaml.safe_load((config.data_root() / TEXT_DIR / TARGETS_FILE).read_text()) or {}
    for name, target in data.items():
        if target.get("step") not in ACTIONS or (target["step"] == "layers" and target.get("layer") not in design.LAYERS):
            raise ProjectError(f"{TARGETS_FILE}: target {name} names a step or layer the writer does not have")
    return data


def state(folder: Path, example: str) -> dict:
    entry = _entry(folder, example)
    stage = catalog.example_stage(folder, example)
    record = manifest(stage)
    status = {name: target["status"] for name, target in record["targets"].items()}
    by_step = {step: [n for n, t in targets().items() if t["step"] == step] for step in ACTIONS}
    pending = [n for n, s in status.items() if s == PENDING]
    key = "staged"
    for step, names in by_step.items():
        if any(n in pending for n in names):
            key = f"no_{step}"
            break
    name = catalog.template_record(folder)["name"]
    return {
        **entry,
        "stage": str(stage),
        "targets": status,
        "captured": [n for n, s in status.items() if s == CAPTURED],
        "absent": [n for n, s in status.items() if s == ABSENT],
        "pending": pending,
        "next": _next(key, name, example, str(stage)),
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
    record = manifest(stage)
    _reset(stage, record, ("background", "layers"))
    record["targets"]["canvas-content"] = _captured(design.CANVAS_FILE, {"box": list(chosen), "raw_size": list(image.size), "chosen": bool(box)})
    _write(stage, record)
    return {"wrote": design.CANVAS_FILE, "box": list(chosen)}


def _background(stage: Path) -> dict:
    canvas = _canvas_image(stage)
    image, finding = design.background(canvas)
    image.save(stage / design.BACKGROUND_FILE, "PNG")
    record = manifest(stage)
    _reset(stage, record, ("layers",))
    record["targets"]["canvas-background"] = _captured(design.BACKGROUND_FILE, finding)
    _write(stage, record)
    return {"wrote": design.BACKGROUND_FILE, **finding}


def _layers(stage: Path, layer: str | None, box: str | None) -> dict:
    canvas = _canvas_image(stage)
    path = stage / design.BACKGROUND_FILE
    if not path.is_file():
        raise ProjectError(f"{path} is missing: run the `background` step first")
    back = design.load(path)
    record = manifest(stage)
    by_layer = {t["layer"]: name for name, t in targets().items() if t["step"] == "layers"}
    if layer or box:
        if layer not in by_layer or not box:
            raise ProjectError(
                f"rerun one layer with `--layer <{'|'.join(by_layer)}> --box left,top,right,bottom`, or `--box none` for a layer the image does not have"
            )
        boxes = {layer: None if box.strip().lower() == NONE else design.parse_box(box, canvas.size)}
        chosen = True
    else:
        boxes = design.layer_boxes(canvas, back)
        chosen = False
    wrote = []
    for name, found in boxes.items():
        target = by_layer[name]
        file = f"canvas-{name}.png"
        if found:
            design.cut(canvas, back, found).save(stage / file, "PNG")
            record["targets"][target] = _captured(file, {"box": list(found), "chosen": chosen})
            wrote.append(file)
        else:
            _discard(stage, file)
            record["targets"][target] = {"status": ABSENT, "chosen": chosen, "at": _now()}
    _write(stage, record)
    return {"wrote": wrote, "boxes": {by_layer[name]: list(b) if b else None for name, b in boxes.items()}}


def _captured(file: str, detail: dict) -> dict:
    return {"status": CAPTURED, "file": file, **detail, "at": _now()}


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
