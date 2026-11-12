KNOWN_OPTIONS = ("heatmap", "databars")
VISUAL_STYLES = ("chart", "grid", "plain")


def visual_options(entry: dict) -> set[str]:
    declared = entry.get("options")
    options = {option for option in declared if isinstance(option, str)} if isinstance(declared, list) else set()
    if entry.get("style") == "grid" and entry.get("visual") in ("tableEx", "pivotTable"):
        options.update(("heatmap", "databars"))
    return options


def visual_effect_problems(style: dict, registry: object) -> list[str]:
    identity = style.get("visual")
    entry = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
    if not isinstance(entry, dict):
        return []
    out = []
    if style.get("gradient") and not entry.get("axis"):
        out.append("the reviewed value gradient requires a bar or column visual")
    options = visual_options(entry)
    for option in ("heatmap", "databars"):
        if style.get(option) and option not in options:
            out.append(f"the reviewed {option} requires a visual supporting that effect")
    if entry.get("visual") in ("pieChart", "donutChart"):
        objects = style.get("objects")
        labels = objects.get("labels") if isinstance(objects, dict) else None
        for item in labels if isinstance(labels, list) else []:
            properties = item.get("properties") if isinstance(item, dict) else None
            position = properties.get("labelPosition") if isinstance(properties, dict) else None
            if position is not None and position not in ("Auto", "InsideEnd", "InsideCenter", "InsideBase", "OutsideEnd"):
                out.append(f"staged label position {position!r} needs a Cartesian chart")
    return out
