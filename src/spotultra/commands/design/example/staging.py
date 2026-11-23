import json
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


def _records() -> dict:
    return config.data(texts.TEXT_DIR, RECORDS_FILE)


STAGE_FILE = _records()["stage_files"]["stage"]
ACTIONS = tuple(_records()["actions"].values())
LOOK_DIR = _records()["stage_files"]["look"]
REVIEWED = _records()["stage"]["reviewed_utc"]
NONE = _records()["option_words"]["none"]
PENDING, ABSENT = _records()["statuses"]["pending"], _records()["statuses"]["absent"]
CAPTURED = _records()["statuses"]["captured"]
CHILD_EXCLUDES = dict(_records()["child_excludes"])
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
LAYOUT_PATH = ("exchange", "layout.yaml")
COMMON_FILE = "common.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["staging"]


def targets() -> dict:
    data = yaml.safe_load((config.data_root() / texts.TEXT_DIR / TARGETS_FILE).read_text()) or {}
    messages, layers, designs = _messages(), _records()["actions"]["layers"], tuple(_records()["designs"].values())
    if not isinstance(data, dict):
        raise ProjectError(messages["not_mapping"].format(file=TARGETS_FILE))
    for name, target in data.items():
        if not isinstance(target, dict) or target.get("step") not in ACTIONS or (target["step"] == layers and target.get("layer") not in constants.LAYERS):
            raise ProjectError(messages["step_or_layer"].format(file=TARGETS_FILE, name=name))
        if "slot" in target and target["slot"] not in slots.ROLES:
            raise ProjectError(messages["slot_role"].format(file=TARGETS_FILE, name=name, roles=config.listed(slots.ROLES)))
        labels = target.get("names", [])
        if not isinstance(labels, list) or any(label not in slots.ROLES for label in labels) or (labels and "slot" not in target):
            raise ProjectError(messages["name_roles"].format(file=TARGETS_FILE, name=name, roles=config.listed(slots.ROLES)))
        text_runs = target.get("text_runs", {})
        if not isinstance(text_runs, dict) or any(label not in labels or run not in template_text_runs.TEXT_RUNS for label, run in text_runs.items()):
            raise ProjectError(messages["text_runs"].format(file=TARGETS_FILE, name=name))
        if "design" in target and (target["step"] != layers or target["design"] not in designs or target.get("slot") != target["design"]):
            raise ProjectError(messages["design_slot"].format(file=TARGETS_FILE, name=name, designs=config.listed(designs)))
        for measured in ("parts", "marks"):
            if not isinstance(target.get(measured, False), bool):
                raise ProjectError(messages["measured"].format(file=TARGETS_FILE, name=name, measured=measured))
        children = target.get("cutouts", [])
        if not isinstance(children, list):
            raise ProjectError(messages["cutouts_list"].format(file=TARGETS_FILE, name=name))
        for child in children:
            spec = data.get(child) if isinstance(child, str) else None
            if target["step"] != layers or not isinstance(spec, dict) or spec.get("step") != layers or spec.get("layer") not in CHILD_EXCLUDES:
                raise ProjectError(messages["child_layer"].format(file=TARGETS_FILE, name=name, child=child))
    settled = set()

    def visit(name: str, ancestors: tuple[str, ...]) -> None:
        if name in ancestors:
            raise ProjectError(messages["cutout_cycle"].format(file=TARGETS_FILE, name=name))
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
            raise ProjectError(catalog_layout.messages("files")["invalid_json"].format(path=path, error=e)) from None
        record = data if isinstance(data, dict) else {}
    key, status = _records()["stage"]["targets"], _records()["target"]["status"]
    listed = record.get(key) if isinstance(record.get(key), dict) else {}
    record[key] = {name: listed.get(name) or {status: PENDING} for name in targets()}
    return record


def entry(root: Path, example: str) -> dict:
    listed = catalog_examples.examples(root)
    key = config.data(*LAYOUT_PATH)["example_manifest"]["example"]
    found = [e for e in listed if e[key] == example or e[key].startswith(example)]
    if len(found) != 1:
        known = config.listed(e[key] for e in listed) or _messages()["none_known"]
        raise ProjectError(_messages()["unknown"].format(example=example, known=known))
    return found[0]


def lock(root: Path, example: str):
    suffix = config.data(MESSAGES_DIR, COMMON_FILE)["files"]["lock_suffix"]
    return storage.lock(catalog_examples.examples_home(root) / catalog_layout.EXAMPLES_LOCKS_DIR / f"{example}{suffix}")


def write(stage: Path, record: dict) -> None:
    path = stage / STAGE_FILE
    try:
        storage.atomic_json(path, record)
    except OSError as e:
        raise ProjectError(_messages()["not_written"].format(path=path, error=e)) from None


def captured(file: str | None, detail: dict) -> dict:
    keys = _records()["target"]
    return {keys["status"]: CAPTURED, **({keys["file"]: file} if file else {}), **detail, keys["at"]: config.now()}


def discard(stage: Path, *names: str) -> None:
    for name in names:
        path = stage / name
        try:
            if path.exists():
                path.unlink()
        except OSError as e:
            raise ProjectError(_messages()["not_discarded"].format(path=path, error=e)) from None


def staged_asset(stage: Path, name: str) -> Path:
    path = storage.child_path(stage, name)
    if path.is_symlink():
        raise ProjectError(_messages()["asset_symlink"].format(path=path))
    return path


def publish_png(image, path: Path, kind: str) -> None:
    try:
        buffer = BytesIO()
        image.save(buffer, _records()["stage_files"]["image_format"])
        storage.atomic_write(path, buffer.getvalue())
    except OSError as e:
        raise ProjectError(_messages()["image_not_written"].format(path=path, kind=kind, error=e)) from None
