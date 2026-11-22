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
from ....exchange import instructions, layout
from ..example.visuals import design as visual_design
from ..templates.library import loading, references, terms
from ..templates.preview import deploy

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
FORMATS_DIR = "formats"
PBIR_FILE = "pbir.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["visuals"]["visual_catalog"]


def _keys() -> dict:
    return layout.names()["template_library"]


def _actions() -> tuple[str, ...]:
    actions = layout.names()["actions"]
    return (actions["list"], actions["check"], actions["install"])


def _summary(library) -> dict:
    result = library.summary()
    components = _keys()["summary"]["components"]
    result[components] = [{key: entry[key] for key in ("id", "native", "bindings") if key in entry} for entry in result.get(components, [])]
    return result


def _authoring(library, native: str, component: str, slot: str | None) -> dict:
    shown, result = _keys()["authoring"], layout.names()["result"]
    given = library.visual_authoring.get(native)
    if given is None:
        if slot:
            raise ProjectError(_messages()["no_authoring"].format(native=native))
        return {}
    if slot:
        selected = given["slots"].get(slot)
        if selected is None:
            raise ProjectError(_messages()["no_slot"].format(component=component, slot=slot))
        return {shown["slot"]: {result["id"]: slot, **selected}}
    guidance = yaml.safe_load((config.data_root() / "example" / "design.yaml").read_text())
    return {
        shown["preview_variants"]: library.preview_variants(native),
        shown["observations"]: visual_design.observations(given, guidance["chart_evidence"]),
        shown["label"]: given.get("label", native),
        shown["palette"]: given["palette"],
        shown["slots"]: {
            name: {shown["label"]: value["label"], shown["target"]: value["target"], shown["controls"]: len(value["properties"])}
            for name, value in given["slots"].items()
        },
        result["next"]: f"inspect a slot's controls with `spotultra visual-catalog list --id {component} --slot <slot-id>`",
    }


def _listing(root: Path, component: str | None = None, validate_report: bool = False, slot: str | None = None) -> dict:
    keys = _keys()
    shown, section = keys["listing"], keys["entry"]["section"]
    home = catalog_content.preview_dir(root)
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root))
    model, library, inventory, warnings = loading.context(home, template["visuals"], template["rules"]["slicers"]["modes"])
    if validate_report:
        references.report(loading.mapping(home / REPORT_FILE), library)
    result = {
        shown["catalog"]: str(root),
        shown["model_file"]: str(home / loading.MODEL_FILE),
        keys["summary"]["model_name"]: model.name,
        layout.names()["result"]["warnings"]: warnings,
    }
    if component:
        prefix = f"{keys['inventory_section']}{keys['section_separator']}"
        selected = None if component.startswith(prefix) else library.lookup(component, include_vocabulary=True)
        if selected is None:
            native_id = component.removeprefix(prefix)
            native = next((entry for entry in inventory["visuals"] if entry["native"] == native_id), None)
            if native is None:
                raise ProjectError(_messages()["unknown_id"].format(component=component))
            selected = {section: keys["inventory_section"], **native}
        identity = config.data(FORMATS_DIR, PBIR_FILE)["visual_types"]["card"] if selected[section] == "figures" else selected["native"]
        return {**result, shown["selected"]: selected, shown["authoring"]: _authoring(library, identity, component, slot)}
    result.update(_summary(library))
    if inventory:
        records = inventory.get("visuals", [])
        statuses = keys["statuses"]
        result[shown["inventory"]] = inventory
        result[shown["inventory_counts"]] = {
            shown["total"]: len(records),
            statuses["ready"]: sum(record.get("status") == statuses["ready"] for record in records),
            statuses["conditional"]: sum(record.get("status") == statuses["conditional"] for record in records),
        }
    return result


def _install(root: Path) -> dict:
    messages, keys = _messages(), _keys()
    source, home = catalog_packaged.settings_source() / catalog_layout.PREVIEW_DIR, catalog_content.preview_dir(root)
    for name in MANAGED_FILES:
        if not (source / name).is_file():
            raise ProjectError(messages["incomplete"].format(path=source / name))
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root), authoring=False)
    model, library, _, warnings = loading.context(source, template["visuals"], template["rules"]["slicers"]["modes"])
    references.report(loading.mapping(source / REPORT_FILE), library)
    if (home / loading.MODEL_FILE).is_file():
        current = loading.mapping(home / loading.MODEL_FILE)
        if current.get("name") != model.name:
            raise ProjectError(messages["model_renamed"])
    files = {name: (source / name).read_bytes() for name in MANAGED_FILES}
    authoring_source = source.parent / catalog_layout.VISUAL_AUTHORING_FILE
    authoring_files = {str(authoring_source.relative_to(source.parent)): authoring_source.read_bytes()}
    for filename in loading.mapping(authoring_source)["visuals"].values():
        path = authoring_source.parent / filename
        authoring_files[str(path.relative_to(source.parent))] = path.read_bytes()
    assets = loading.mapping(source / loading.EXTENSIONS_FILE).get("assets", {})
    if not isinstance(assets, dict):
        raise ProjectError(messages["assets_mapping"])
    for name, entry in assets.items():
        if not isinstance(name, str) or not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ProjectError(messages["asset_files"])
        relative = Path(entry["file"])
        path = source / relative
        if relative.is_absolute() or ".." in relative.parts or not path.resolve().is_relative_to(source.resolve()):
            raise ProjectError(messages["asset_place"])
        if not path.is_file():
            raise ProjectError(messages["asset_missing"].format(path=path))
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
    shown = keys["listing"]
    return {
        shown["catalog"]: str(root),
        keys["summary"]["model_name"]: model.name,
        shown["installed"]: installed,
        **_summary(library),
        layout.names()["result"]["warnings"]: warnings,
        shown["ok"]: True,
    }


def run(action: str | None = None, component: str | None = None, slot: str | None = None) -> dict:
    check = layout.names()["actions"]["check"]
    actions = layout.names()["actions"]
    chosen = action or actions["list"]
    if slot and (chosen != actions["list"] or not component):
        raise ProjectError(_messages()["slot_needs_id"])
    if chosen not in _actions():
        raise ProjectError(_messages()["action"].format(actions=config.listed(_actions())))
    if component and chosen != actions["list"]:
        raise ProjectError(_messages()["id_list_only"])
    root = catalog_roots.catalog_root()
    if chosen == actions["install"]:
        return _install(root)
    result = _listing(root, component, validate_report=chosen == check, slot=slot)
    return {**result, **({_keys()["listing"]["ok"]: True} if chosen == check else {})}


def register(command) -> None:
    names = layout.names()
    c = command("visual-catalog", project=False, exchange=True)
    c.arg(names["arguments"]["action"], nargs="?", choices=[*_actions(), names["actions"]["preview"]])
    c.arg(instructions.option("id"))
    c.arg(instructions.option("slot"))
    c.arg(instructions.option("workspace"))


def invoke(args):
    action = getattr(args, layout.names()["arguments"]["action"])
    if action == layout.names()["actions"]["preview"] and args.slot is None:
        return deploy.catalog_preview(args.id, getattr(args, instructions.dest("workspace")), args)
    return run(action, args.id, args.slot)
