import math

from .... import config
from .. import headers
from .. import theme as theming
from . import objects as object_checks
from . import scalars, text_runs

MESSAGES_PATH = ("messages", "core", "report.yaml")


def figure_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("figure"), dict):
            continue
        where, chosen = f"slots[{index}].figure", entry["figure"]
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += object_checks.object_problems(f"{where}.{part}", chosen[part])
            missing: list[str] = []
            filled = theming.fill_value(chosen[part], values, f"{where}.{part}", missing)
            out += missing
            numeric = (
                {
                    "spacing": ("verticalSpacing",),
                    "padding": ("paddingUniform",),
                    "layout": ("paddingUniform",),
                    "shapeCustomRectangle": ("rectangleRoundedCurve",),
                }
                if part == "objects"
                else {"border": ("radius",)}
            )
            if isinstance(filled, dict):
                for kind, keys in numeric.items():
                    for item in filled.get(kind, []) if isinstance(filled.get(kind), list) else []:
                        properties = item.get("properties") if isinstance(item, dict) else None
                        if not isinstance(properties, dict):
                            continue
                        for key in keys:
                            if key in properties and not (scalars.number(properties[key]) and math.isfinite(properties[key]) and properties[key] >= 0):
                                out.append(f"`{where}.{part}.{kind}.{key}` must be a finite number, zero or more")
            if part == "objects" and isinstance(filled, dict):
                for role in ("value", "label"):
                    for item in filled.get(role, []) if isinstance(filled.get(role), list) else []:
                        properties = item.get("properties") if isinstance(item, dict) else None
                        if not isinstance(properties, dict) or "fontSize" not in properties:
                            continue
                        size = properties["fontSize"]
                        if not (scalars.number(size) and math.isfinite(size) and size > 0):
                            out.append(f"`{where}.objects.{role}.fontSize` must be a finite numeric size above zero")
        if "label_text" in chosen:
            text = chosen["label_text"]
            if not isinstance(text, dict):
                out.append(f"`{where}.label_text` must be a mapping of transform and character_spacing")
            else:
                out += [f"`{where}.label_text.{key}` is not a label text setting" for key in text if key not in ("transform", "character_spacing")]
                out += [f"`{where}.label_text{problem}" for problem in text_runs.text_run_problems(text)]
                if text.get("transform", "none") not in text_runs.TRANSFORMS:
                    out.append(config.data(*MESSAGES_PATH)["template"]["label_transform"].format(where=where, transforms=config.listed(text_runs.TRANSFORMS)))
                if text.get("character_spacing", "") not in ("", " ", "\u2009", "\u200a"):
                    out.append(config.data(*MESSAGES_PATH)["template"]["label_spacing"].format(where=where))
    return out


def control_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out, seen = [], set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("control"), dict):
            continue
        items = entry["control"].get("items")
        if not isinstance(items, list):
            continue
        for child, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            where = f"slots[{index}].control.items[{child}]"
            identity = item.get("id")
            if isinstance(identity, str):
                if identity in seen:
                    out.append(f"`{where}.id` must be unique across control slots")
                seen.add(identity)
            for part in ("objects", "container"):
                if part not in item:
                    continue
                out += object_checks.object_problems(f"{where}.{part}", item[part])
                missing: list[str] = []
                filled = theming.fill_value(item[part], values, f"{where}.{part}", missing)
                out += missing
                if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("shape"), list):
                    for shape in filled["shape"]:
                        if not isinstance(shape, dict) or not isinstance(shape.get("properties"), dict):
                            continue
                        for key in ("rectangleRoundedCurve", "roundEdge"):
                            if key in shape["properties"] and (type(shape["properties"][key]) is not int or shape["properties"][key] < 0):
                                out.append(f"`{where}.objects.shape.{key}` must be a whole number, zero or above")
            missing = []
            label = theming.fill_value(item.get("label_style"), values, f"{where}.label_style", missing)
            out += missing
            typography = {key: value for key, value in label.items() if key != "alignment"} if isinstance(label, dict) else label
            out += [f"`{where}.label_style{problem}" for problem in text_runs.text_run_problems(typography, require_typography=item.get("label") is not None)]
            if isinstance(label, dict) and "alignment" in label and label["alignment"] not in ("left", "center", "right"):
                out.append(config.data(*MESSAGES_PATH)["template"]["label_alignment"].format(where=where))
    return out


def header_problems(layout: dict, values: dict) -> list[str]:
    out = []
    for index, slot in enumerate(layout.get("slots") or []):
        header = slot.get("header") if isinstance(slot, dict) else None
        if not isinstance(header, dict):
            continue
        surface = header.get("surface")
        if isinstance(surface, dict):
            for part in ("objects", "container"):
                out += object_checks.object_problems(f"slots[{index}].header.surface.{part}", surface.get(part))
                theming.fill_value(surface.get(part), values, f"slots[{index}].header.surface.{part}", out)
            filled_surface = theming.fill_value(surface, values, f"slots[{index}].header.surface", [])
            out += [f"slots[{index}]: {problem}" for problem in headers.definition_problems({**header, "surface": filled_surface})]
        for child in header.get("items", []) if isinstance(header.get("items"), list) else []:
            if not isinstance(child, dict) or child.get("kind") != "text" or not isinstance(child.get("style"), dict):
                continue
            where = f"slots[{index}].header.{child.get('id', 'text')}"
            style = theming.fill_value(child["style"], values, where, out)
            out += [
                f"{where}: {problem}"
                for problem in text_runs.text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
            ]
            if style.get("alignment") not in ("left", "center", "right"):
                out.append(config.data(*MESSAGES_PATH)["template"]["item_alignment"].format(where=where))
            if (
                isinstance(child.get("content"), dict)
                and "intent" in child["content"]
                and (style.get("transform", "none") != "none" or style.get("character_spacing", ""))
            ):
                out.append(f"{where}: dynamic header text requires normal case and spacing")
    return out
