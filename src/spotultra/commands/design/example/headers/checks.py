import hashlib
import json

from ..... import config, datafiles
from .....core.report import pbir
from .....core.report.template import objects as template_objects
from .....core.report.template import scalars as template_scalars
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError
from . import design, styles


def fingerprint(entry: dict) -> str:
    keys = design.records()
    element, target = keys["element"], keys["target"]
    looked = (element["box"], element["fill"], element["around"], element["outline"], element["ink"])
    measured = [
        {
            **{key: item[key] for key in looked if key in item},
            "parts": [{key: part[key] for key in looked if key in part} for part in item.get(element["parts"], [])],
        }
        for item in design.layer_elements(entry)
    ]
    data = {"design": entry.get(target["design"]), "names": entry.get(target["names"]), "elements": measured}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _properties(objects: dict, name: str, state: bool = False) -> dict:
    names = pbir.names()
    entries = objects.get(name)
    if not isinstance(entries, list):
        return {}
    selector = {names["selector"]["id"]: names["selector_values"]["default"]} if state else None
    for entry in entries:
        if isinstance(entry, dict) and entry.get(names["objects"]["selector"]) == selector and isinstance(entry.get(names["objects"]["properties"]), dict):
            return entry[names["objects"]["properties"]]
    return {}


def _surface_problems(surface: dict, source: dict) -> list[str]:
    if not all(isinstance(surface.get(key), dict) for key in ("objects", "container")):
        return []
    names, keys, texts = pbir.names(), design.records()["header_surface"], design.messages()
    shown, props, solid = names["objects"], names["properties"], names["fill"]["solid"]
    objects, container = surface["objects"], surface["container"]
    radius = source[keys["radius"]]
    shape = names["tile_shape_values"]["rectangle"] if radius == 0 else names["tile_shape_values"]["rounded"]
    out = []
    if _properties(objects, shown["shape"]) != {props["tile_shape"]: shape, props["rectangle_rounded_curve"]: radius}:
        out.append(texts["surface_shape"])
    shared = config.data(*datafiles.MESSAGES_DESIGN)["example"]["design"]
    for kind, sample, color, label in (
        (shown["fill"], keys["background"], props["fill_color"], shared["surface_background_name"]),
        (shown["outline"], keys["border"], props["line_color"], shared["surface_border_name"]),
    ):
        present = source[sample] is not None
        if _properties(objects, kind).get(props["show"]) is not present:
            out.append(texts["surface_visibility"].format(sample=label))
        properties = _properties(objects, kind, True)
        if present:
            fill = properties.get(color)
            if not isinstance(fill, dict) or set(fill) != {solid} or not template_scalars.colour(fill[solid]):
                out.append(texts["surface_colour"].format(sample=label))
        filled = kind == shown["fill"]
        if properties.get(props["transparency"] if filled else props["weight"]) != (0 if filled else 1):
            out.append(texts["surface_appearance"].format(sample=label))
    for key in (shown["title"], shown["background"], shown["border"], shown["drop_shadow"], shown["visual_header"]):
        if _properties(container, key).get(props["show"]) is not False:
            out.append(texts["container_shown"].format(key=key))
    if _properties(container, shown["padding"], True) != dict.fromkeys((props["left"], props["top"], props["right"], props["bottom"]), 0):
        out.append(texts["container_padding"])
    return out


def problems(entry: dict) -> list[str]:
    keys, texts = design.records(), design.messages()
    target, styled, group_keys, item_keys = keys["target"], keys["style_record"], keys["header_design"], keys["header_item"]
    image = config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]
    if entry.get(target["status"]) != keys["statuses"]["captured"]:
        return []
    try:
        chosen = design.validate(entry, entry.get(target["design"]))
    except ProjectError as error:
        return [str(error)]
    records = entry.get(target["header_visuals"])
    if not chosen and not records:
        return []
    out = []
    if entry.get(target["header_visuals_source"]) != fingerprint(entry):
        out.append(texts["visuals_stale"])
    if not isinstance(records, list):
        return [*out, texts["visuals_list"]]
    expected, seen = {tuple(group[group_keys["box"]]): group for group in chosen}, set()
    for group in records:
        if (
            not isinstance(group, dict)
            or set(group) != {styled["box"], styled["surface"], styled["items"]}
            or design.as_box(group[styled["box"]]) not in expected
        ):
            out.append(texts["visuals_box"])
            continue
        box = tuple(group[styled["box"]])
        if box in seen:
            out.append(texts["visuals_once"])
        seen.add(box)
        _saved_surface_problems(group, expected, box, styled, group_keys, texts, out)
        if not isinstance(group[styled["items"]], list):
            out.append(texts["visuals_children"])
            continue
        _saved_item_problems(group, expected, box, styled, group_keys, item_keys, image, texts, out)
    if seen != set(expected):
        out.append(texts["visuals_cover"])
    return out


def _saved_surface_problems(group, expected, box, styled, group_keys, texts, out) -> None:
    surface = group[styled["surface"]]
    if not isinstance(surface, dict) or set(surface) != {"objects", "container"}:
        out.append(texts["surface_keys"])
    else:
        for key in ("objects", "container"):
            out += template_objects.object_problems(texts["surface_part"].format(key=key), surface[key])
        out += _surface_problems(surface, expected[box][group_keys["surface"]])


def _saved_item_problems(group, expected, box, styled, group_keys, item_keys, image, texts, out) -> None:
    originals = {item[item_keys["id"]]: item for item in expected[box][group_keys["items"]]}
    saved_ids = [item.get("id") for item in group[styled["items"]] if isinstance(item, dict)]
    if len(saved_ids) != len(originals) or any(not isinstance(identity, str) for identity in saved_ids) or set(saved_ids) != set(originals):
        out.append(texts["visuals_each"])
    for item in group[styled["items"]]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
            continue
        source = originals[item["id"]]
        compiled = {"id", "kind", "box", "asset"} if source[item_keys["kind"]] == image else {"id", "kind", "box", "style", "content"}
        if set(item) != compiled or any(item.get(key) != source[item_keys[key]] for key in ("id", "kind", "box")):
            out.append(texts["visuals_child"])
            continue
        if source[item_keys["kind"]] == image:
            if item["asset"] != styles.asset_file(source[item_keys["id"]]):
                out.append(texts["image_asset"])
            continue
        if item["content"] != source[item_keys["content"]]:
            out.append(texts["text_content"])
        style = item["style"]
        if not isinstance(style, dict):
            out.append(texts["text_style"])
            continue
        typography = source[item_keys["typography"]]
        if style.get("alignment") != source[item_keys["alignment"]] or any(style.get(key) != value for key, value in typography.items()):
            out.append(texts["text_typography"])
        out += template_text_runs.text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
