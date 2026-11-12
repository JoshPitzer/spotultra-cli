from pathlib import Path

import yaml

from .....core import visual_vocabulary
from .....core.catalog import content as catalog_content
from .....core.catalog import records as catalog_records
from .....core.model import spec as model_spec
from .....errors import ProjectError
from . import terms
from .catalog import Catalog

MODEL_FILE = "model.yaml"
INVENTORY_FILE = "native-inventory.yaml"
EXTENSIONS_FILE = visual_vocabulary.EXTENSIONS_FILE


def mapping(path: Path) -> dict:
    if not path.is_file():
        raise ProjectError(f"{path} is missing; `spotultra visual-catalog install` installs the shared visual library")
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(f"{path}: cannot read visual catalog data: {error}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a visual catalog mapping")
    return data


def context(home: Path, registry: dict, modes: dict):
    data = mapping(home / terms.CATALOG_FILE)
    rules = data.get("model_rules")
    if not isinstance(rules, dict) or not rules:
        raise ProjectError("the visual catalog must declare its shared model_rules; `spotultra visual-catalog install` installs them")
    mapping(home / MODEL_FILE)
    mapping(home / EXTENSIONS_FILE)
    inventory = mapping(home / INVENTORY_FILE)
    model, warnings = model_spec.load(home / MODEL_FILE, rules=rules)
    library = Catalog.read(home / terms.CATALOG_FILE, model, registry, modes)
    _inventory_problems(inventory, library)
    return model, library, inventory, warnings


def _inventory_problems(inventory: dict, library) -> None:
    records = inventory.get("visuals")
    if inventory.get("model") != MODEL_FILE or not isinstance(records, list) or not records:
        raise ProjectError("the native visual inventory must name the shared model and contain its visual records")
    seen = set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("native"), str) or not record["native"] or record["native"] in seen:
            raise ProjectError("the native visual inventory needs unique native identifiers")
        seen.add(record["native"])
        if record.get("status") not in ("ready", "conditional"):
            raise ProjectError(f"native visual {record['native']} must declare ready or conditional status")
        ids = record.get("catalog_ids")
        if not isinstance(ids, list) or any(not isinstance(identity, str) or not identity for identity in ids):
            raise ProjectError(f"native visual {record['native']} must declare its catalog ids")
        if record["status"] != "ready":
            continue
        if not ids:
            raise ProjectError(f"native visual {record['native']} cannot be ready without a predefined catalog entry")
        for identity in ids:
            entry = library.describe(identity)
            native = "cardVisual" if entry["section"] == "figures" else entry.get("native")
            if native != record["native"]:
                raise ProjectError(f"catalog entry {identity} does not match its advertised native visual {record['native']}")


def load(root: Path, registry: dict | None = None, modes: dict | None = None):
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root)) if registry is None or modes is None else None
    registry = template["visuals"] if registry is None else registry
    modes = template["rules"]["slicers"]["modes"] if modes is None else modes
    model, library, _, _ = context(catalog_content.preview_dir(root), registry, modes)
    return model, library
