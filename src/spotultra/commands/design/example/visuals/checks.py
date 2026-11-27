import hashlib
import json
from copy import deepcopy

from .....core.report import authoring as native_authoring
from .....core.report import pbir, slots
from .....core.report.layout import bounds
from .....core.report.template import objects as template_objects
from .....core.report.template import scalars as template_scalars
from .....errors import ProjectError
from .. import measurements
from . import design, samples, styles

STYLE_KEYS = set(slots.VISUAL_KEYS) - {"preview_component", "legend_binding", "unrepresented"}


def fingerprint(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> str:
    keys = samples.records()
    element, choice, target = keys["element"], keys["visual_panel"], keys["target"]
    looked = tuple(element[name] for name in ("box", "fill", "around", "outline", "ink", "marks", "parts"))
    measured = [{key: item[key] for key in looked if key in item} for item in measurements.layer_elements(entry)]
    source = {"design": entry.get(target["design"]), "elements": measured}
    named = [item for item in entry.get(target["design"]) or [] if isinstance(item, dict) and item.get(choice["appearance"])]
    if named:
        source["authoring"] = [
            {
                "visual": item[choice["visual"]],
                "slots": {name: design.authoring_definition(item[choice["visual"]], registry, authoring)["slots"][name] for name in item[choice["appearance"]]},
            }
            for item in named
        ]
    if authoring is not None:
        container = pbir.names()["visual_config"]["container_objects"]
        source["native_formatting"] = [
            {
                "visual": item[choice["visual"]],
                "objects": native_authoring.native_capabilities(design.authoring_definition(item[choice["visual"]], registry, authoring)),
                "container": native_authoring.native_capabilities(design.authoring_definition(item[choice["visual"]], registry, authoring), container),
            }
            for item in entry.get(target["design"]) or []
            if isinstance(item, dict) and isinstance(item.get(choice["visual"]), str)
        ]
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _databar_problems(value: object, grid: dict | None) -> list[str]:
    keys, texts = samples.records(), samples.messages()
    grid_keys, column_keys, bars_keys = keys["visual_grid"], keys["visual_column"], keys["visual_databars"]
    columns = [column for column in grid[grid_keys["columns"]] if column[column_keys["databars"]] is not None] if grid else []
    if not isinstance(value, list) or len(value) != len(columns):
        return [texts["styles_databars"]]
    out = []
    compiled = set(slots.DATABAR_KEYS)
    for item, column in zip(value, columns, strict=True):
        if not isinstance(item, dict) or set(item) != compiled:
            out.append(texts["styles_databar_keys"])
            continue
        if item["index"] != column[column_keys["index"]] or item["type"] != column[column_keys["type"]]:
            out.append(texts["styles_databar_column"])
        bars = column[column_keys["databars"]]
        for key in ("positive", "negative", "axis"):
            if (bars[bars_keys[key]] is None) != (item[key] is None) or (item[key] is not None and not template_scalars.colour(item[key])):
                out.append(texts["styles_databar_colours"])
        for key in ("hide_text", "reverse"):
            if type(item[key]) is not bool or item[key] != bars[bars_keys[key]]:
                out.append(texts["styles_databar_flags"])
    return out


def problems(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> list[str]:
    keys, texts, vocab = samples.records(), samples.messages(), pbir.names()
    target, styled, choice = keys["target"], keys["style_record"], keys["visual_panel"]
    chart_keys, marks_keys, grid_keys, role_keys = keys["visual_chart"], keys["visual_marks"], keys["visual_grid"], keys["visual_role"]
    objects = vocab["objects"]
    if entry.get(target["status"]) != keys["statuses"]["captured"]:
        return []
    try:
        chosen = design.validate(entry, entry.get(target["design"]), registry, authoring)
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get(target["visual_styles_source"]) != fingerprint(entry, registry, authoring):
        out.append(texts["styles_stale"])
    records = entry.get(target["visual_styles"])
    if not isinstance(records, list):
        return [*out, texts["styles_list"]]
    expected, seen = {tuple(item[choice["box"]]): item for item in chosen}, set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {styled["box"], styled["style"]} or bounds(item[styled["box"]]) not in expected:
            out.append(texts["styles_box"])
            continue
        box = tuple(item[styled["box"]])
        if box in seen:
            out.append(texts["styles_once"])
        seen.add(box)
        style = item[styled["style"]]
        if not isinstance(style, dict) or set(style) - {"preview_component", "legend_binding", "unrepresented"} != STYLE_KEYS:
            out.append(texts["styles_keys"])
            continue
        _style_problems(out, expected, box, style, choice, texts, chart_keys, role_keys, marks_keys, grid_keys, objects, keys, registry, authoring)
    if seen != set(expected):
        out.append(texts["styles_cover"])
    return out


def _style_problems(out, expected, box, style, choice, texts, chart_keys, role_keys, marks_keys, grid_keys, objects, keys, registry, authoring) -> None:
    original = expected[box]
    if any(style.get(key) != original.get(choice[key]) for key in ("preview_component", "unrepresented")):
        out.append(texts["styles_preserved"])
    if style.get("legend_binding") != (((original.get(choice["chart"]) or {}).get(chart_keys["legend"]) or {}).get(role_keys["binding"])):
        out.append(texts["styles_legend"])
    if style["kind"] != original[choice["kind"]]:
        out.append(texts["styles_kind"])
    if style["visual"] != original[choice["visual"]]:
        out.append(texts["styles_identity"])
    palette = style["palette"]
    if not isinstance(palette, list) or len(palette) != len(original[choice["palette"]]) or any(not template_scalars.colour(color) for color in palette):
        out.append(texts["styles_palette"])
    out += _databar_problems(style["databars"], original[choice["grid"]])
    chart, grid = original[choice["chart"]], original[choice["grid"]]
    for key, expected_flag in (
        ("gradient", chart[chart_keys["marks"]][marks_keys["gradient"]] if chart else False),
        ("heatmap", grid.get(grid_keys["heatmap"], False) if grid else False),
    ):
        if type(style[key]) is not bool or style[key] != expected_flag:
            out.append(texts["styles_flag"].format(key=key))
    for part in ("objects", "container"):
        out += template_objects.object_problems(texts["styles_part"].format(part=part), style[part])
    explicit = design.named_appearance(original, registry, authoring)
    for part in ("objects", "container"):
        actual = style[part] if isinstance(style[part], dict) else {}
        for group, entries in explicit[part].items():
            for wanted in entries:
                held = next((item for item in actual.get(group, []) if item.get(objects["selector"]) == wanted.get(objects["selector"])), {})
                if any(held.get(objects["properties"], {}).get(key) != value for key, value in wanted[objects["properties"]].items()):
                    out.append(texts["styles_appearance"])
    shadow = {objects["drop_shadow"]: styles.single(styles.shadow_properties(original[choice["surface"]][keys["visual_surface"]["shadow"]]))}
    for group, entries in explicit["container"].items():
        pbir.merge_entries(shadow, group, deepcopy(entries))
    if isinstance(style["container"], dict) and style["container"].get(objects["drop_shadow"]) != shadow[objects["drop_shadow"]]:
        out.append(texts["styles_shadow"])
