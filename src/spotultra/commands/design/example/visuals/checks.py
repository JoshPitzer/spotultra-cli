import hashlib
import json
from copy import deepcopy

from .....core.report import authoring as native_authoring
from .....core.report import pbir
from .....core.report.template import objects as template_objects
from .....core.report.template import scalars as template_scalars
from .....errors import ProjectError
from . import design, samples, styles

STYLE_KEYS = {"kind", "visual", "palette", "objects", "container", "gradient", "heatmap", "databars"}


def fingerprint(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> str:
    measured = [{key: item[key] for key in ("box", "fill", "around", "outline", "ink", "marks", "parts") if key in item} for item in samples.panels(entry)]
    source = {"design": entry.get("design"), "elements": measured}
    named = [item for item in entry.get("design") or [] if isinstance(item, dict) and item.get("appearance")]
    if named:
        source["authoring"] = [
            {
                "visual": item["visual"],
                "slots": {name: design.authoring_definition(item["visual"], registry, authoring)["slots"][name] for name in item["appearance"]},
            }
            for item in named
        ]
    if authoring is not None:
        source["native_formatting"] = [
            {
                "visual": item["visual"],
                "objects": native_authoring.native_capabilities(design.authoring_definition(item["visual"], registry, authoring)),
                "container": native_authoring.native_capabilities(design.authoring_definition(item["visual"], registry, authoring), "visualContainerObjects"),
            }
            for item in entry.get("design") or []
            if isinstance(item, dict) and isinstance(item.get("visual"), str)
        ]
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _databar_problems(value: object, grid: dict | None) -> list[str]:
    columns = [column for column in grid["columns"] if column["databars"] is not None] if grid else []
    if not isinstance(value, list) or len(value) != len(columns):
        return ["compiled data bars must cover exactly their reviewed columns"]
    out = []
    keys = {"index", "type", "positive", "negative", "axis", "hide_text", "reverse"}
    for item, column in zip(value, columns, strict=True):
        if not isinstance(item, dict) or set(item) != keys:
            out.append("compiled data bars must state index, type, colors, hide_text and reverse")
            continue
        if item["index"] != column["index"] or item["type"] != column["type"]:
            out.append("compiled data bars must retain their reviewed column index and type")
        for key in ("positive", "negative", "axis"):
            if (column["databars"][key] is None) != (item[key] is None) or (item[key] is not None and not template_scalars.colour(item[key])):
                out.append("compiled data-bar colors must retain every reviewed sample")
        for key in ("hide_text", "reverse"):
            if type(item[key]) is not bool or item[key] != column["databars"][key]:
                out.append("compiled data bars must retain their reviewed flags")
    return out


def problems(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = design.validate(entry, entry.get("design"), registry, authoring)
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("visual_styles_source") != fingerprint(entry, registry, authoring):
        out.append("visual styles are missing or stale for the current staged design")
    records = entry.get("visual_styles")
    if not isinstance(records, list):
        return [*out, "visual styles must be a list of measured panel boxes and compiled styles"]
    expected, seen = {tuple(item["box"]): item for item in chosen}, set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {"box", "style"} or samples.boxed(item["box"]) not in expected:
            out.append("visual styles must name only current measured panel boxes")
            continue
        box = tuple(item["box"])
        if box in seen:
            out.append("visual styles must name each panel once")
        seen.add(box)
        style = item["style"]
        if not isinstance(style, dict) or set(style) - {"preview_component", "legend_binding", "unrepresented"} != STYLE_KEYS:
            out.append("each compiled visual style must contain kind, visual, palette, objects, container, gradient, heatmap and databars")
            continue
        original = expected[box]
        if any(style.get(key) != original.get(key) for key in ("preview_component", "unrepresented")):
            out.append("compiled visual must preserve the reviewed preview component and unrepresented features")
        if style.get("legend_binding") != (((original.get("chart") or {}).get("legend") or {}).get("binding")):
            out.append("compiled visual must retain the reviewed legend binding")
        if style["kind"] != original["kind"]:
            out.append("compiled visual kind must retain its interpreted panel family")
        if style["visual"] != original["visual"]:
            out.append("compiled visual identity must retain its reviewed catalog kind")
        palette = style["palette"]
        if not isinstance(palette, list) or len(palette) != len(original["palette"]) or any(not template_scalars.colour(color) for color in palette):
            out.append("compiled panel palette must contain the measured colors for every reviewed sample")
        out += _databar_problems(style["databars"], original["grid"])
        for key in ("gradient", "heatmap"):
            expected_flag = (
                original["chart"]["marks"][key] if key == "gradient" and original["chart"] else original["grid"].get(key, False) if original["grid"] else False
            )
            if type(style[key]) is not bool or style[key] != expected_flag:
                out.append(f"compiled visual {key} must retain its interpreted choice")
        for part in ("objects", "container"):
            out += template_objects.object_problems(f"visual.{part}", style[part])
        explicit = design.named_appearance(original, registry, authoring)
        for part in ("objects", "container"):
            actual = style[part] if isinstance(style[part], dict) else {}
            for group, entries in explicit[part].items():
                for wanted in entries:
                    held = next((item for item in actual.get(group, []) if item.get("selector") == wanted.get("selector")), {})
                    if any(held.get("properties", {}).get(key) != value for key, value in wanted["properties"].items()):
                        out.append("compiled visual appearance must retain its reviewed named slot values")
        shadow = {"dropShadow": styles.single(styles.shadow_properties(original["surface"]["shadow"]))}
        for group, entries in explicit["container"].items():
            pbir.merge_entries(shadow, group, deepcopy(entries))
        if isinstance(style["container"], dict) and style["container"].get("dropShadow") != shadow["dropShadow"]:
            out.append("compiled visual shadow must retain its reviewed settings")
    if seen != set(expected):
        out.append("visual styles must cover exactly the current visual panels")
    return out
