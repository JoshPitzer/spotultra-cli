from pathlib import Path

import yaml

from .... import config
from ....core import storage
from ....core.catalog import content as catalog_content
from ....core.catalog import layout as catalog_layout
from ....core.catalog import packaged as catalog_packaged
from ....core.catalog import records as catalog_records
from ....core.catalog import roots as catalog_roots
from ....errors import ProjectError
from ..example.visuals import design as visual_design
from ..templates.library import loading, references, terms
from ..templates.preview import deploy

ACTIONS = ("list", "check", "install")
REPORT_FILE = "report.yaml"
MANAGED_FILES = (
    loading.MODEL_FILE,
    terms.CATALOG_FILE,
    loading.INVENTORY_FILE,
    loading.EXTENSIONS_FILE,
    REPORT_FILE,
)
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["visuals"]["visual_catalog"]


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
        "observations": visual_design.observations(given, guidance["chart_evidence"]),
        "label": given.get("label", native),
        "palette": given["palette"],
        "slots": {name: {"label": value["label"], "target": value["target"], "controls": len(value["properties"])} for name, value in given["slots"].items()},
        "next": f"inspect a slot's controls with `spotultra visual-catalog list --id {component} --slot <slot-id>`",
    }


def _listing(root: Path, component: str | None = None, validate_report: bool = False, slot: str | None = None) -> dict:
    home = catalog_content.preview_dir(root)
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root))
    model, library, inventory, warnings = loading.context(home, template["visuals"], template["rules"]["slicers"]["modes"])
    if validate_report:
        references.report(loading.mapping(home / REPORT_FILE), library)
    result = {"catalog": str(root), "model_file": str(home / loading.MODEL_FILE), "model_name": model.name, "warnings": warnings}
    if component:
        selected = None if component.startswith("inventory:") else library.lookup(component, include_vocabulary=True)
        if selected is None:
            native_id = component.removeprefix("inventory:")
            native = next((entry for entry in inventory["visuals"] if entry["native"] == native_id), None)
            if native is None:
                raise ProjectError(f"unknown visual catalog id {component!r}; `spotultra visual-catalog list` shows available ids")
            selected = {"section": "inventory", **native}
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
    source, home = catalog_packaged.settings_source() / catalog_layout.PREVIEW_DIR, catalog_content.preview_dir(root)
    for name in MANAGED_FILES:
        if not (source / name).is_file():
            raise ProjectError(f"shipped visual catalog is incomplete: {source / name} is missing")
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root), authoring=False)
    model, library, _, warnings = loading.context(source, template["visuals"], template["rules"]["slicers"]["modes"])
    references.report(loading.mapping(source / REPORT_FILE), library)
    if (home / loading.MODEL_FILE).is_file():
        current = loading.mapping(home / loading.MODEL_FILE)
        if current.get("name") != model.name:
            raise ProjectError("visual catalog installation refuses to change the existing shared preview model name")
    files = {name: (source / name).read_bytes() for name in MANAGED_FILES}
    authoring_source = source.parent / catalog_layout.VISUAL_AUTHORING_FILE
    authoring_files = {str(authoring_source.relative_to(source.parent)): authoring_source.read_bytes()}
    for filename in loading.mapping(authoring_source)["visuals"].values():
        path = authoring_source.parent / filename
        authoring_files[str(path.relative_to(source.parent))] = path.read_bytes()
    assets = loading.mapping(source / loading.EXTENSIONS_FILE).get("assets", {})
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
        raise ProjectError(_messages()["action"].format(actions=config.listed(ACTIONS)))
    if component and chosen != "list":
        raise ProjectError("--id selects a prebound component with `visual-catalog list` only")
    root = catalog_roots.catalog_root()
    if chosen == "install":
        return _install(root)
    result = _listing(root, component, validate_report=chosen == "check", slot=slot)
    return {**result, **({"ok": True} if chosen == "check" else {})}


def register(command) -> None:
    c = command("visual-catalog", project=False, exchange=True)
    c.arg("action", nargs="?", choices=[*ACTIONS, "preview"])
    c.arg("--id")
    c.arg("--slot")
    c.arg("--workspace")


def invoke(args):
    if args.action == "preview" and args.slot is None:
        return deploy.catalog_preview(args.id, args.workspace, args)
    return run(args.action, args.id, args.slot)
