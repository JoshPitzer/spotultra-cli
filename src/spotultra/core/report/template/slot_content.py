import math

from .... import config
from .. import headers
from .. import theme as theming
from . import objects as object_checks
from . import scalars, text_runs

MESSAGES_PATH = ("messages", "core", "report.yaml")
VALUES_PATH = ("report", "template.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
HEADERS_PATH = ("report", "headers.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["template"]


def _member(where: str, key: str) -> str:
    return config.data(*PBIR_VALUES_PATH)["styled"]["member"].format(where=where, key=key)


def figure_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    texts = _texts()
    none, spacings = config.data(*PBIR_VALUES_PATH)["text"]["transforms"]["none"], tuple(config.data(*VALUES_PATH)["character_spacings"].values())
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("figure"), dict):
            continue
        where, chosen = texts["where_figure"].format(index=index), entry["figure"]
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += object_checks.object_problems(_member(where, part), chosen[part])
            missing: list[str] = []
            filled = theming.fill_value(chosen[part], values, _member(where, part), missing)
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
                                out.append(texts["slot_number"].format(where=where, part=part, kind=kind, key=key))
            if part == "objects" and isinstance(filled, dict):
                for role in ("value", "label"):
                    for item in filled.get(role, []) if isinstance(filled.get(role), list) else []:
                        properties = item.get("properties") if isinstance(item, dict) else None
                        if not isinstance(properties, dict) or "fontSize" not in properties:
                            continue
                        size = properties["fontSize"]
                        if not (scalars.number(size) and math.isfinite(size) and size > 0):
                            out.append(texts["slot_font_size"].format(where=where, role=role))
        if "label_text" in chosen:
            text = chosen["label_text"]
            if not isinstance(text, dict):
                out.append(texts["slot_label_text"].format(where=where))
            else:
                out += [texts["slot_label_key"].format(where=where, key=key) for key in text if key not in ("transform", "character_spacing")]
                out += [texts["slot_label_problem"].format(where=where, problem=problem) for problem in text_runs.text_run_problems(text)]
                if text.get("transform", none) not in text_runs.TRANSFORMS:
                    out.append(texts["label_transform"].format(where=where, transforms=config.listed(text_runs.TRANSFORMS)))
                if text.get("character_spacing", "") not in spacings:
                    out.append(texts["label_spacing"].format(where=where))
    return out


def control_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    texts = _texts()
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
            where = texts["where_control_item"].format(index=index, child=child)
            identity = item.get("id")
            if isinstance(identity, str):
                if identity in seen:
                    out.append(texts["slot_control_id"].format(where=where))
                seen.add(identity)
            for part in ("objects", "container"):
                if part not in item:
                    continue
                out += object_checks.object_problems(_member(where, part), item[part])
                missing: list[str] = []
                filled = theming.fill_value(item[part], values, _member(where, part), missing)
                out += missing
                if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("shape"), list):
                    for shape in filled["shape"]:
                        if not isinstance(shape, dict) or not isinstance(shape.get("properties"), dict):
                            continue
                        for key in ("rectangleRoundedCurve", "roundEdge"):
                            if key in shape["properties"] and (type(shape["properties"][key]) is not int or shape["properties"][key] < 0):
                                out.append(texts["slot_shape"].format(where=where, key=key))
            missing = []
            label = theming.fill_value(item.get("label_style"), values, _member(where, "label_style"), missing)
            out += missing
            typography = {key: value for key, value in label.items() if key != "alignment"} if isinstance(label, dict) else label
            out += [
                texts["slot_label_style"].format(where=where, problem=problem)
                for problem in text_runs.text_run_problems(typography, require_typography=item.get("label") is not None)
            ]
            if isinstance(label, dict) and "alignment" in label and label["alignment"] not in text_runs.TEXT_ALIGNMENTS:
                out.append(texts["label_alignment"].format(where=where))
    return out


def header_problems(layout: dict, values: dict) -> list[str]:
    texts = _texts()
    none, text = config.data(*PBIR_VALUES_PATH)["text"]["transforms"]["none"], config.data(*HEADERS_PATH)["item_kinds"]["text"]
    out = []
    for index, slot in enumerate(layout.get("slots") or []):
        header = slot.get("header") if isinstance(slot, dict) else None
        if not isinstance(header, dict):
            continue
        surface = header.get("surface")
        if isinstance(surface, dict):
            where = texts["where_header_surface"].format(index=index)
            for part in ("objects", "container"):
                out += object_checks.object_problems(_member(where, part), surface.get(part))
                theming.fill_value(surface.get(part), values, _member(where, part), out)
            filled_surface = theming.fill_value(surface, values, where, [])
            out += [
                texts["slot_problem"].format(index=index, problem=problem) for problem in headers.definition_problems({**header, "surface": filled_surface})
            ]
        for child in header.get("items", []) if isinstance(header.get("items"), list) else []:
            if not isinstance(child, dict) or child.get("kind") != text or not isinstance(child.get("style"), dict):
                continue
            where = texts["where_header_item"].format(index=index, id=child.get("id", text))
            style = theming.fill_value(child["style"], values, where, out)
            out += [
                texts["where_problem"].format(where=where, problem=problem)
                for problem in text_runs.text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
            ]
            if style.get("alignment") not in text_runs.TEXT_ALIGNMENTS:
                out.append(texts["item_alignment"].format(where=where))
            if (
                isinstance(child.get("content"), dict)
                and "intent" in child["content"]
                and (style.get("transform", none) != none or style.get("character_spacing", ""))
            ):
                out.append(texts["slot_dynamic"].format(where=where))
    return out
