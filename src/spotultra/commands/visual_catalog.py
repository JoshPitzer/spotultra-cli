from pathlib import Path

import yaml

from .. import config
from ..core import catalog, storage, visual_vocabulary
from ..core.model import spec as model_spec
from ..errors import ProjectError
from . import example_visuals, preview_content

ACTIONS = ("list", "check", "install")
MODEL_FILE = "model.yaml"
INVENTORY_FILE = "native-inventory.yaml"
EXTENSIONS_FILE = visual_vocabulary.EXTENSIONS_FILE
REPORT_FILE = "report.yaml"
MANAGED_FILES = (MODEL_FILE, preview_content.CATALOG_FILE, INVENTORY_FILE, EXTENSIONS_FILE, REPORT_FILE)


def _mapping(path: Path) -> dict:
    if not path.is_file():
        raise ProjectError(f"{path} is missing; `spotultra visual-catalog install` installs the shared visual library")
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as error:
        raise ProjectError(f"{path}: cannot read visual catalog data: {error}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a visual catalog mapping")
    return data


def _context(home: Path, registry: dict, modes: dict):
    data = _mapping(home / preview_content.CATALOG_FILE)
    rules = data.get("model_rules")
    if not isinstance(rules, dict) or not rules:
        raise ProjectError("the visual catalog must declare its shared model_rules; `spotultra visual-catalog install` installs them")
    _mapping(home / MODEL_FILE)
    _mapping(home / EXTENSIONS_FILE)
    inventory = _mapping(home / INVENTORY_FILE)
    model, warnings = model_spec.load(home / MODEL_FILE, rules=rules)
    library = preview_content.Catalog.read(home / preview_content.CATALOG_FILE, model, registry, modes)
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
    template = catalog.read_report_template(catalog.report_template_dir(root)) if registry is None or modes is None else None
    registry = template["visuals"] if registry is None else registry
    modes = template["rules"]["slicers"]["modes"] if modes is None else modes
    model, library, _, _ = _context(catalog.preview_dir(root), registry, modes)
    return model, library


def _summary(library) -> dict:
    result = library.summary()
    result["components"] = [{key: entry[key] for key in ("id", "native", "bindings") if key in entry} for entry in result.get("components", [])]
    return result


def _authoring(library, native: str, component: str, slot: str | None) -> dict:
    given = library.visual_authoring.get(native)
    if given is None:
        if slot:
            raise ProjectError(f"native visual {native!r} has no ready authoring definition")
        return {}
    if slot:
        selected = given["slots"].get(slot)
        if selected is None:
            raise ProjectError(f"visual {component!r} has no authoring slot {slot!r}; inspect its named slots with `visual-catalog list --id {component}`")
        return {"slot": {"id": slot, **selected}}
    guidance = yaml.safe_load((config.data_root() / "example" / "design.yaml").read_text())
    return {
        "preview_variants": library.preview_variants(native),
        "observations": example_visuals.observations(given, guidance["chart_evidence"]),
        "label": given.get("label", native),
        "palette": given["palette"],
        "slots": {name: {"label": value["label"], "target": value["target"], "controls": len(value["properties"])} for name, value in given["slots"].items()},
        "next": f"inspect a slot's controls with `spotultra visual-catalog list --id {component} --slot <slot-id>`",
    }


def _listing(root: Path, component: str | None = None, validate_report: bool = False, slot: str | None = None) -> dict:
    home = catalog.preview_dir(root)
    template = catalog.read_report_template(catalog.report_template_dir(root))
    model, library, inventory, warnings = _context(home, template["visuals"], template["rules"]["slicers"]["modes"])
    if validate_report:
        preview_content.report(_mapping(home / REPORT_FILE), library)
    result = {"catalog": str(root), "model_file": str(home / MODEL_FILE), "model_name": model.name, "warnings": warnings}
    if component:
        native = next((entry for entry in inventory["visuals"] if entry["native"] == component), None)
        if native is not None:
            selected = {"section": "inventory", **native}
            identity = native["native"]
        else:
            selected = library.describe(component, include_vocabulary=True)
            identity = "cardVisual" if selected["section"] == "figures" else selected["native"]
        return {**result, "selected": selected, "authoring": _authoring(library, identity, component, slot)}
    result.update(_summary(library))
    if inventory:
        records = inventory.get("visuals", [])
        result["inventory"] = inventory
        result["inventory_counts"] = {
            "total": len(records),
            "ready": sum(record.get("status") == "ready" for record in records),
            "conditional": sum(record.get("status") == "conditional" for record in records),
        }
    return result


def _install(root: Path) -> dict:
    source, home = catalog.settings_source() / catalog.PREVIEW_DIR, catalog.preview_dir(root)
    for name in MANAGED_FILES:
        if not (source / name).is_file():
            raise ProjectError(f"shipped visual catalog is incomplete: {source / name} is missing")
    template = catalog.read_report_template(catalog.report_template_dir(root), authoring=False)
    model, library, _, warnings = _context(source, template["visuals"], template["rules"]["slicers"]["modes"])
    preview_content.report(_mapping(source / REPORT_FILE), library)
    if (home / MODEL_FILE).is_file():
        current = _mapping(home / MODEL_FILE)
        if current.get("name") != model.name:
            raise ProjectError("visual catalog installation refuses to change the existing shared preview model name")
    files = {name: (source / name).read_bytes() for name in MANAGED_FILES}
    authoring_source = source.parent / catalog.VISUAL_AUTHORING_FILE
    authoring_files = {str(authoring_source.relative_to(source.parent)): authoring_source.read_bytes()}
    for filename in _mapping(authoring_source)["visuals"].values():
        path = authoring_source.parent / filename
        authoring_files[str(path.relative_to(source.parent))] = path.read_bytes()
    assets = _mapping(source / EXTENSIONS_FILE).get("assets", {})
    if not isinstance(assets, dict):
        raise ProjectError("shipped visual catalog assets must be a mapping")
    for name, entry in assets.items():
        if not isinstance(name, str) or not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ProjectError("shipped visual catalog assets must name their managed source files")
        relative = Path(entry["file"])
        path = source / relative
        if relative.is_absolute() or ".." in relative.parts or not path.resolve().is_relative_to(source.resolve()):
            raise ProjectError("shipped visual catalog assets must stay inside the managed preview directory")
        if not path.is_file():
            raise ProjectError(f"shipped visual catalog asset is missing: {path}")
        files[str(relative)] = path.read_bytes()
    installed = []
    for name, data in files.items():
        destination = home / name
        if destination.is_file() and destination.read_bytes() == data:
            continue
        storage.atomic_write(destination, data)
        installed.append(name)
    for name, data in authoring_files.items():
        destination = home.parent / name
        if not destination.is_file() or destination.read_bytes() != data:
            storage.atomic_write(destination, data)
            installed.append(name)
    return {"catalog": str(root), "model_name": model.name, "installed": installed, **_summary(library), "warnings": warnings, "ok": True}


def run(action: str | None = None, component: str | None = None, slot: str | None = None) -> dict:
    chosen = action or "list"
    if slot and (chosen != "list" or not component):
        raise ProjectError("--slot requires a selected visual with `visual-catalog list --id <component-id>`")
    if chosen not in ACTIONS:
        raise ProjectError(f"visual-catalog action must be one of {', '.join(ACTIONS)}")
    if component and chosen != "list":
        raise ProjectError("--id selects a prebound component with `visual-catalog list` only")
    root = catalog.resolve(None, Path.cwd())
    if chosen == "install":
        return _install(root)
    result = _listing(root, component, validate_report=chosen == "check", slot=slot)
    return {**result, **({"ok": True} if chosen == "check" else {})}
