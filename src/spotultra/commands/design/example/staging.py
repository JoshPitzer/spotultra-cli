import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import yaml

from .... import config
from ....core import storage
from ....core.catalog import examples as catalog_examples
from ....core.catalog import layout as catalog_layout
from ....core.design import constants
from ....core.report import slots
from ....core.report.template import text_runs as template_text_runs
from ....errors import ProjectError
from . import texts

TARGETS_FILE = "targets.yaml"
RECORDS_FILE = "records.yaml"
STAGE_FILE = "stage.json"
ACTIONS = ("canvas", "background", "layers", "render", "review", "measure")
LOOK_DIR = "_look"
REVIEWED = "reviewed_utc"
NONE = "none"
PENDING, ABSENT = "pending", "absent"
CAPTURED = config.data(texts.TEXT_DIR, RECORDS_FILE)["statuses"]["captured"]
CHILD_EXCLUDES = {"controls": "control_excludes", "slicers": "slicer_excludes", "figures": "figure_excludes", "navigation": "navigation_excludes"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
LAYOUT_PATH = ("exchange", "layout.yaml")
COMMON_FILE = "common.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["staging"]


def targets() -> dict:
    data = yaml.safe_load((config.data_root() / texts.TEXT_DIR / TARGETS_FILE).read_text()) or {}
    if not isinstance(data, dict):
        raise ProjectError(f"{TARGETS_FILE}: expected a target mapping")
    for name, target in data.items():
        if not isinstance(target, dict) or target.get("step") not in ACTIONS or (target["step"] == "layers" and target.get("layer") not in constants.LAYERS):
            raise ProjectError(f"{TARGETS_FILE}: target {name} names a step or layer the writer does not have")
        if "slot" in target and target["slot"] not in slots.ROLES:
            raise ProjectError(_messages()["slot_role"].format(file=TARGETS_FILE, name=name, roles=config.listed(slots.ROLES)))
        labels = target.get("names", [])
        if not isinstance(labels, list) or any(label not in slots.ROLES for label in labels) or (labels and "slot" not in target):
            raise ProjectError(_messages()["name_roles"].format(file=TARGETS_FILE, name=name, roles=config.listed(slots.ROLES)))
        text_runs = target.get("text_runs", {})
        if not isinstance(text_runs, dict) or any(label not in labels or run not in template_text_runs.TEXT_RUNS for label, run in text_runs.items()):
            raise ProjectError(f"{TARGETS_FILE}: target {name} maps named elements to text runs the report writer uses")
        if "design" in target and (
            target["step"] != "layers"
            or target["design"] not in ("header", "navigation", "slicer", "figure", "visual", "control")
            or target.get("slot") != target["design"]
        ):
            raise ProjectError(_messages()["design_slot"].format(file=TARGETS_FILE, name=name))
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


def entry(root: Path, example: str) -> dict:
    listed = catalog_examples.examples(root)
    found = [e for e in listed if e["example"] == example or e["example"].startswith(example)]
    if len(found) != 1:
        known = config.listed(e[config.data(*LAYOUT_PATH)["example_manifest"]["example"]] for e in listed) or _messages()["none_known"]
        raise ProjectError(_messages()["unknown"].format(example=example, known=known))
    return found[0]


def lock(root: Path, example: str):
    suffix = config.data(MESSAGES_DIR, COMMON_FILE)["files"]["lock_suffix"]
    return storage.lock(catalog_examples.examples_home(root) / catalog_layout.EXAMPLES_LOCKS_DIR / f"{example}{suffix}")


def write(stage: Path, record: dict) -> None:
    path = stage / STAGE_FILE
    try:
        storage.atomic_text(path, json.dumps(record, indent=1) + "\n")
    except OSError as e:
        raise ProjectError(f"{path}: could not write image stage: {e}") from None


def captured(file: str | None, detail: dict) -> dict:
    return {"status": CAPTURED, **({"file": file} if file else {}), **detail, "at": now()}


def discard(stage: Path, *names: str) -> None:
    for name in names:
        path = stage / name
        try:
            if path.exists():
                path.unlink()
        except OSError as e:
            raise ProjectError(f"{path}: could not discard image: {e}") from None


def staged_asset(stage: Path, name: str) -> Path:
    path = storage.child_path(stage, name)
    if path.is_symlink():
        raise ProjectError(f"{path}: a reviewed image asset cannot be a symbolic link")
    return path


def publish_png(image, path: Path, kind: str) -> None:
    try:
        buffer = BytesIO()
        image.save(buffer, "PNG")
        storage.atomic_write(path, buffer.getvalue())
    except OSError as e:
        raise ProjectError(f"{path}: could not write {kind}: {e}") from None


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
