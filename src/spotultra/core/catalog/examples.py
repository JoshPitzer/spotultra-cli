import hashlib
import json
import uuid
from pathlib import Path

from ... import config
from ...errors import ProjectError
from .. import storage
from . import layout


def examples_home(root: Path) -> Path:
    return root / layout.SETTINGS_DIR / layout.EXAMPLES_DIR


def examples(root: Path) -> list[dict]:
    path = examples_home(root) / layout.EXAMPLES_MANIFEST
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except ValueError as e:
        raise ProjectError(layout.messages("files")["invalid_json"].format(path=path, error=e)) from None
    return list(data.get(layout.exchange_names()["example_manifest"]["images"]) or []) if isinstance(data, dict) else []


def add_example(root: Path, source: str | Path) -> dict:
    path = Path(source).expanduser()
    if not path.is_file():
        raise ProjectError(layout.not_found(path))
    if path.suffix.lower() not in layout.EXAMPLE_SUFFIXES:
        raise ProjectError(layout.messages("examples")["not_image"].format(name=path.name, suffixes=config.listed(layout.EXAMPLE_SUFFIXES)))
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    home = examples_home(root)
    keys = layout.exchange_names()["example_manifest"]
    with storage.lock(home / layout.EXAMPLES_LOCKS_DIR / layout.exchange_names()["catalog_files"]["manifest_lock"]):
        listed = examples(root)
        same = next((e for e in listed if e.get(keys["sha256"]) == digest), None)
        if same:
            raw = example_raw(root, same)
            restored = not raw.is_file()
            if restored:
                storage.atomic_write(raw, data)
            return {**same, "already_stored": True, "raw_restored": restored, "examples": listed}
        entry = {keys["example"]: str(uuid.uuid4()), keys["extension"]: path.suffix.lower(), keys["sha256"]: digest, keys["shared_utc"]: config.now()}
        raw = example_raw(root, entry)
        try:
            storage.atomic_write(raw, data)
            listed = [*listed, entry]
            storage.atomic_json(home / layout.EXAMPLES_MANIFEST, {keys["images"]: listed})
        except BaseException:
            try:
                committed = any(e.get(keys["example"]) == entry[keys["example"]] for e in examples(root))
            except (OSError, ProjectError):
                committed = True
            if not committed:
                raw.unlink(missing_ok=True)
            raise
    return {**entry, "examples": listed}


def example_raw(root: Path, entry: dict) -> Path:
    names = layout.exchange_names()
    keys = names["example_manifest"]
    raw = names["catalog_files"]["raw_example"].format(example=entry[keys["example"]], extension=entry[keys["extension"]])
    return examples_home(root) / layout.EXAMPLES_RAW_DIR / raw


def example_stage(root: Path, example: str) -> Path:
    return examples_home(root) / layout.EXAMPLES_STAGE_DIR / example
