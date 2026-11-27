from pathlib import Path

import yaml

from ..... import config, datafiles
from .....core.catalog import content as catalog_content
from .....core.catalog import records as catalog_records
from .....core.project import REPORT_FILE
from .....errors import ProjectError
from .....exchange import layout
from ...example.visuals import design as visual_design
from ...templates.library import loading, references
from . import common


def _authoring(library, native: str, component: str, slot: str | None) -> dict:
    shown, result = common.keys()["authoring"], layout.names()["result"]
    given = library.visual_authoring.get(native)
    if given is None:
        if slot:
            raise ProjectError(common.messages()["no_authoring"].format(native=native))
        return {}
    if slot:
        selected = given["slots"].get(slot)
        if selected is None:
            raise ProjectError(common.messages()["no_slot"].format(component=component, slot=slot))
        return {shown["slot"]: {result["id"]: slot, **selected}}
    guidance = yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_DESIGN)).read_text())
    return {
        shown["preview_variants"]: library.preview_variants(native),
        shown["observations"]: visual_design.observations(given, guidance["chart_evidence"]),
        shown["label"]: given.get("label", native),
        shown["palette"]: given["palette"],
        shown["slots"]: {
            name: {shown["label"]: value["label"], shown["target"]: value["target"], shown["controls"]: len(value["properties"])}
            for name, value in given["slots"].items()
        },
        result["next"]: common.messages()["next_slot"].format(component=component),
    }


def listing(root: Path, component: str | None = None, validate_report: bool = False, slot: str | None = None) -> dict:
    keys = common.keys()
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
                raise ProjectError(common.messages()["unknown_id"].format(component=component))
            selected = {section: keys["inventory_section"], **native}
        identity = config.data(*datafiles.FORMATS_PBIR)["visual_types"]["card"] if selected[section] == "figures" else selected["native"]
        return {**result, shown["selected"]: selected, shown["authoring"]: _authoring(library, identity, component, slot)}
    result.update(common.summary(library))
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
