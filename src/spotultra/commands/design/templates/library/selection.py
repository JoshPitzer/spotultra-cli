import re
from copy import deepcopy

from ..... import config, datafiles
from .....core.report import slots
from .....errors import ProjectError
from . import terms
from .catalog import Catalog


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["library"]


def selected(library: Catalog, slot, index: int) -> tuple[dict, str]:
    registry = library.registry
    kind = slot.visual.get("visual")
    if not slot.visual and registry:
        kind = list(registry)[index % len(registry)]
    if kind not in registry:
        raise ProjectError(_messages()["identity_unknown"])
    native = registry[kind]["visual"]
    records = [entry for entry in library.visuals if entry["native"] == native]
    pin = slot.visual.get("preview_component")
    if pin or kind not in library.vocabulary:
        explicit = next((entry for entry in records if entry["id"] == (pin or kind)), None)
        if explicit is not None:
            return explicit, kind
        if pin:
            raise ProjectError(_messages()["component_pin"].format(pin=pin, native=native))
    bars = slot.visual.get("databars") or []
    indexes = {item["index"] for item in bars}
    if registry[kind]["style"] == "grid":
        fitting = [entry for entry in records if indexes <= set(library.numeric(entry["id"]))]
        if fitting:
            defaults = [entry for entry in fitting if entry.get("default")]
            if defaults:
                return defaults[0], kind
            leading = [entry for entry in fitting if (0 in library.numeric(entry["id"])) == (0 in indexes)]
            candidates = leading or fitting
            return min(candidates, key=lambda entry: len(library.value_fields(entry))), kind
        return max(records, key=lambda entry: len(library.numeric(entry["id"]))), kind
    pbir = config.data(*datafiles.FORMATS_PBIR)
    objects, show = pbir["objects"], pbir["properties"]["show"]
    legend = any(item.get(objects["properties"], {}).get(show) is True for item in slot.visual.get("objects", {}).get(objects["legend"], []))
    default = next(entry for entry in records if entry.get("default"))
    binding = slot.visual.get("legend_binding")
    if binding or legend:
        profile = library.visual_authoring.get(native, {}).get("palette", {})
        if binding is None and slots.supports_legend("measures", library.bound_roles(default), profile):
            return default, kind
        compatible = [entry for entry in records if slots.supports_legend(binding or "series", library.bound_roles(entry), profile)]
        if compatible:
            return (default if default in compatible else compatible[0]), kind
    return default, kind


def visual(catalog: Catalog, slot, index: int = 0) -> dict:
    entry, kind = selected(catalog, slot, index)
    return catalog.adapt(entry, kind)


def figure(catalog: Catalog, slot, index: int = 0):
    if slot.figure.get("components"):
        composites = catalog.composites
        if not composites:
            raise ProjectError(_messages()["composite_missing"])
        figures = config.data(*datafiles.REPORT_FIGURES)
        roles = figures["roles"]
        unbound = tuple(roles[name] for name in figures["unbound_roles"])
        record = composites[index % len(composites)]
        children = {}
        for child in slot.figure["components"]:
            role = child["role"]
            if role not in unbound:
                children[child["id"]] = deepcopy(record["comparison" if role in (roles["comparison_label"], roles["comparison_value"]) else role])
        return {record["primary"]: None, "components": children}
    records = [
        entry for entry in catalog.figures if not isinstance(entry["definition"], dict) or not any(key in entry["definition"] for key in ("with", "trend"))
    ]
    return deepcopy(records[index % len(records)]["definition"])


def slicer(catalog: Catalog, slot, modes: dict, index: int = 0) -> str:
    mode = slot.slicer.get("mode")
    identity = terms.mode_identity(modes.get(mode)) if mode else None
    desired = slot.slicer.get("field_type")
    records = [entry for entry in catalog.slicers if identity is None or catalog.slicer_identity(entry) == identity]
    if not records:
        raise ProjectError(_messages()["slicer_missing"])
    typed = [entry for entry in records if desired is None or entry["field_type"] == desired]
    records = typed or records
    exact = [entry for entry in records if entry["mode"] == mode]
    records = exact or records
    if desired is None and mode and identity and identity[1] in (*terms.RANGE_MODES, *terms.RELATIVE_MODES):
        dates = [entry for entry in records if entry["field_type"] == terms.FIELD_TYPES["date"]]
        records = dates or records
    entry = records[index % len(records)]
    match = re.fullmatch(terms.pattern("slicer_definition"), entry["definition"])
    return match.group(1) + match.group(3)
