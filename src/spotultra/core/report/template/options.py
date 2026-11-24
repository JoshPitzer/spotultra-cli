from .... import config, datafiles

KNOWN_OPTIONS = tuple(config.data(*datafiles.REPORT_TEMPLATE)["options"].values())
VISUAL_STYLES = tuple(config.data(*datafiles.REPORT_SLOTS)["visual_kinds"].values())


def visual_options(entry: dict) -> set[str]:
    declared = entry.get("options")
    options = {option for option in declared if isinstance(option, str)} if isinstance(declared, list) else set()
    types = config.data(*datafiles.FORMATS_PBIR)["visual_types"]
    if entry.get("style") == config.data(*datafiles.REPORT_SLOTS)["visual_kinds"]["grid"] and entry.get("visual") in (types["table"], types["matrix"]):
        options.update(KNOWN_OPTIONS)
    return options


def visual_effect_problems(style: dict, registry: object) -> list[str]:
    identity = style.get("visual")
    entry = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
    if not isinstance(entry, dict):
        return []
    out = []
    texts, vocab = config.data(*datafiles.MESSAGES_CORE_REPORT)["template"], config.data(*datafiles.FORMATS_PBIR)
    if style.get("gradient") and not entry.get("axis"):
        out.append(texts["effect_gradient"])
    options = visual_options(entry)
    for option in KNOWN_OPTIONS:
        if style.get(option) and option not in options:
            out.append(texts["effect_option"].format(option=option))
    if entry.get("visual") in (vocab["visual_types"]["pie"], vocab["visual_types"]["donut"]):
        objects = style.get("objects")
        labels = objects.get("labels") if isinstance(objects, dict) else None
        for item in labels if isinstance(labels, list) else []:
            properties = item.get("properties") if isinstance(item, dict) else None
            position = properties.get("labelPosition") if isinstance(properties, dict) else None
            if position is not None and position not in vocab["label_position_values"]["pie"]:
                out.append(texts["effect_label_position"].format(position=position))
    return out
