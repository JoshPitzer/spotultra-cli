from .... import config
from .. import theme as theming
from . import objects as object_checks
from . import options, scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
SLOTS_PATH = ("report", "slots.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["template"]


def _member(where: str, key: str) -> str:
    return config.data(*PBIR_VALUES_PATH)["styled"]["member"].format(where=where, key=key)


def slicer_problems(layout: dict, rules: object, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    modes = rules.get("slicers", {}).get("modes", {}) if isinstance(rules, dict) and isinstance(rules.get("slicers"), dict) else {}
    modes = modes if isinstance(modes, dict) else {}
    texts, ranges = _texts(), config.data(*PBIR_PATH)["slicer_mode_values"]["range"]
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("slicer"), dict):
            continue
        where, chosen = texts["where_slicer"].format(index=index), entry["slicer"]
        if "mode" in chosen and (not isinstance(chosen["mode"], str) or chosen["mode"] not in modes):
            out.append(texts["slicer_mode"].format(where=where, modes=config.listed(modes)))
        mode = modes.get(chosen.get("mode")) if isinstance(chosen.get("mode"), str) else None
        native = mode.get("mode") if isinstance(mode, dict) else mode
        if str(native or "").lower() in ranges and chosen.get("field_type") == config.data(*SLOTS_PATH)["field_types"]["text"]:
            out.append(texts["slot_range_mode"].format(where=where))
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += object_checks.object_problems(_member(where, part), chosen[part])
            missing: list[str] = []
            filled = theming.fill_value(chosen[part], values, _member(where, part), missing)
            out += missing
            if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("layout"), list):
                for item in filled["layout"]:
                    properties = item.get("properties") if isinstance(item, dict) else None
                    if not isinstance(properties, dict):
                        continue
                    for key in ("rowCount", "columnCount"):
                        if key in properties and not (scalars.whole(properties[key]) and properties[key] > 0):
                            out.append(texts["slot_layout_count"].format(where=where, key=key))
                    if "cellPadding" in properties and not (scalars.number(properties["cellPadding"]) and properties["cellPadding"] >= 0):
                        out.append(texts["slot_cell_padding"].format(where=where))
    return out


def visual_problems(layout: dict, values: dict, registry: object = None) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    texts = _texts()
    out = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("visual"), dict):
            continue
        chosen = entry["visual"]
        where = texts["where_visual"].format(index=index)
        effective = {**chosen, "objects": theming.fill_value(chosen.get("objects") or {}, values, _member(where, "objects"), [])}
        out += [texts["slot_effect"].format(where=where, problem=problem) for problem in options.visual_effect_problems(effective, registry)]
        identity = chosen.get("visual")
        if identity is not None:
            native = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
            if not isinstance(native, dict):
                out.append(texts["slot_visual_kind"].format(where=where))
            elif native.get("style") != chosen.get("kind"):
                out.append(texts["slot_visual_family"].format(where=where, kind=chosen.get("kind")))
        if isinstance(chosen.get("palette"), list):
            out += [texts["slot_palette"].format(where=where) for color in chosen["palette"] if not scalars.colour(color)]
        if isinstance(chosen.get("databars"), list):
            for item in chosen["databars"]:
                if not isinstance(item, dict):
                    continue
                for key in ("positive", "negative", "axis"):
                    color = item.get(key)
                    if (key == "positive" or color is not None) and not scalars.colour(color):
                        out.append(texts["slot_databar_colour" if key == "positive" else "slot_databar_colour_or_null"].format(where=where, key=key))
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            where = _member(texts["where_visual"].format(index=index), part)
            out += object_checks.object_problems(where, chosen[part])
            missing = []
            theming.fill_value(chosen[part], values, where, missing)
            out += missing
    return out
