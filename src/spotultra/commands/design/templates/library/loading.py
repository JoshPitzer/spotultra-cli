from pathlib import Path

import yaml

from ..... import config
from .....core import visual_vocabulary
from .....core.catalog import content as catalog_content
from .....core.catalog import records as catalog_records
from .....core.model import spec as model_spec
from .....errors import ProjectError
from .....exchange import layout
from . import terms
from .catalog import Catalog

MODEL_FILE = "model.yaml"
INVENTORY_FILE = "native-inventory.yaml"
EXTENSIONS_FILE = visual_vocabulary.EXTENSIONS_FILE
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
FORMATS_DIR = "formats"
PBIR_FILE = "pbir.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def mapping(path: Path) -> dict:
    if not path.is_file():
        raise ProjectError(_messages()["library_missing"].format(path=path))
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(_messages()["unreadable"].format(path=path, error=error)) from None
    if not isinstance(data, dict):
        raise ProjectError(_messages()["not_mapping"].format(path=path))
    return data


def context(home: Path, registry: dict, modes: dict):
    data = mapping(home / terms.CATALOG_FILE)
    rules = data.get("model_rules")
    if not isinstance(rules, dict) or not rules:
        raise ProjectError(_messages()["no_model_rules"])
    mapping(home / MODEL_FILE)
    mapping(home / EXTENSIONS_FILE)
    inventory = mapping(home / INVENTORY_FILE)
    model, warnings = model_spec.load(home / MODEL_FILE, rules=rules)
    library = Catalog.read(home / terms.CATALOG_FILE, model, registry, modes)
    _inventory_problems(inventory, library)
    return model, library, inventory, warnings


def _inventory_problems(inventory: dict, library) -> None:
    texts, keys = _messages(), layout.names()["template_library"]
    statuses, section, card = keys["statuses"], keys["entry"]["section"], config.data(FORMATS_DIR, PBIR_FILE)["visual_types"]["card"]
    records = inventory.get("visuals")
    if inventory.get("model") != MODEL_FILE or not isinstance(records, list) or not records:
        raise ProjectError(texts["inventory_invalid"])
    seen = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("native"), str) or not record["native"] or record["native"] in seen:
            raise ProjectError(texts["inventory_natives"])
        seen.add(record["native"])
        if record.get("status") not in (statuses["ready"], statuses["conditional"]):
            raise ProjectError(texts["inventory_status"].format(native=record["native"]))
        ids = record.get("catalog_ids")
        if not isinstance(ids, list) or any(not isinstance(identity, str) or not identity for identity in ids):
            raise ProjectError(texts["inventory_ids"].format(native=record["native"]))
        if record["status"] != statuses["ready"]:
            continue
        if not ids:
            raise ProjectError(texts["inventory_unready"].format(native=record["native"]))
        for identity in ids:
            entry = library.describe(identity)
            native = card if entry[section] == "figures" else entry.get("native")
            if native != record["native"]:
                raise ProjectError(texts["inventory_mismatch"].format(identity=identity, native=record["native"]))


def load(root: Path, registry: dict | None = None, modes: dict | None = None):
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root)) if registry is None or modes is None else None
    registry = template["visuals"] if registry is None else registry
    modes = template["rules"]["slicers"]["modes"] if modes is None else modes
    model, library, _, _ = context(catalog_content.preview_dir(root), registry, modes)
    return model, library
