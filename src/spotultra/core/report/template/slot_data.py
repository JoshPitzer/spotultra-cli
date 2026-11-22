from .... import config
from .. import theme as theming
from . import objects as object_checks
from . import options, scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")


def slicer_problems(layout: dict, rules: object, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    modes = rules.get("slicers", {}).get("modes", {}) if isinstance(rules, dict) and isinstance(rules.get("slicers"), dict) else {}
    modes = modes if isinstance(modes, dict) else {}
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("slicer"), dict):
            continue
        where, chosen = f"slots[{index}].slicer", entry["slicer"]
        if "mode" in chosen and (not isinstance(chosen["mode"], str) or chosen["mode"] not in modes):
            out.append(config.data(*MESSAGES_PATH)["template"]["slicer_mode"].format(where=where, modes=config.listed(modes)))
        mode = modes.get(chosen.get("mode")) if isinstance(chosen.get("mode"), str) else None
        native = mode.get("mode") if isinstance(mode, dict) else mode
        if str(native or "").lower() in ("between", "before", "after", "lessthan", "greaterthan") and chosen.get("field_type") == "text":
            out.append(f"`{where}.field_type`: a range mode requires a date or number field")
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += object_checks.object_problems(f"{where}.{part}", chosen[part])
            missing: list[str] = []
            filled = theming.fill_value(chosen[part], values, f"{where}.{part}", missing)
            out += missing
            if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("layout"), list):
                for item in filled["layout"]:
                    properties = item.get("properties") if isinstance(item, dict) else None
                    if not isinstance(properties, dict):
                        continue
                    for key in ("rowCount", "columnCount"):
                        if key in properties and not (scalars.whole(properties[key]) and properties[key] > 0):
                            out.append(f"`{where}.objects.layout.{key}` must be a whole number above zero")
                    if "cellPadding" in properties and not (scalars.number(properties["cellPadding"]) and properties["cellPadding"] >= 0):
                        out.append(f"`{where}.objects.layout.cellPadding` must be a number, zero or more")
    return out


def visual_problems(layout: dict, values: dict, registry: object = None) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("visual"), dict):
            continue
        chosen = entry["visual"]
        where = f"slots[{index}].visual"
        effective = {**chosen, "objects": theming.fill_value(chosen.get("objects") or {}, values, f"{where}.objects", [])}
        out += [f"`{where}`: {problem}" for problem in options.visual_effect_problems(effective, registry)]
        identity = chosen.get("visual")
        if identity is not None:
            native = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
            if not isinstance(native, dict):
                out.append(f"`{where}.visual` must name a kind from visuals.yaml")
            elif native.get("style") != chosen.get("kind"):
                out.append(f"`{where}.visual` must belong to the reviewed {chosen.get('kind')} family")
        if isinstance(chosen.get("palette"), list):
            out += [f"`{where}.palette` must contain only #RRGGBB colours" for color in chosen["palette"] if not scalars.colour(color)]
        if isinstance(chosen.get("databars"), list):
            for item in chosen["databars"]:
                if not isinstance(item, dict):
                    continue
                for key in ("positive", "negative", "axis"):
                    color = item.get(key)
                    if (key == "positive" or color is not None) and not scalars.colour(color):
                        out.append(f"`{where}.databars.{key}` must be a #RRGGBB colour{' or null' if key != 'positive' else ''}")
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            where = f"slots[{index}].visual.{part}"
            out += object_checks.object_problems(where, chosen[part])
            missing = []
            theming.fill_value(chosen[part], values, where, missing)
            out += missing
    return out
