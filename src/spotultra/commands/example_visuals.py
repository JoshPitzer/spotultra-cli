import hashlib
import json
import math
from copy import deepcopy

from ..core.design import constants, elements, shades
from ..core.report import authoring as native_authoring
from ..core.report import pbir, slots, theme
from ..errors import ProjectError, SpecError

CHOICE_KEYS = {"box", "kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid"}
ROLE_KEYS = {"box", "alignment", "typography"}
SURFACE_KEYS = {"background", "border", "radius", "shadow", "padding"}
STYLE_KEYS = {"kind", "visual", "palette", "objects", "container", "gradient", "heatmap", "databars"}
LEGEND_POSITIONS = ("Top", "TopCenter", "TopRight", "Left", "Right", "LeftCenter", "RightCenter", "Bottom", "BottomCenter", "BottomRight")
LABEL_POSITIONS = ("Auto", "InsideEnd", "OutsideEnd", "InsideCenter", "InsideBase", "Above", "Under")
INSIDE = "Inside"
SHADOW_KEYS = {"evidence", "position", "color", "angle", "blur", "distance", "spread", "transparency"}
OUTLINE_BITS = {"top": 1, "right": 2, "bottom": 4, "left": 8}


def _elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            found.setdefault(tuple(item["box"]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def _box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _sample(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = _box(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(f"--design: visual {name} box must lie within its measured panel: {value} is not inside {list(parent)}")
    return list(box)


def _role(value: object, parent: tuple, name: str, background: bool = False) -> dict:
    keys = ROLE_KEYS | ({"background", "outline"} if background else set())
    if not isinstance(value, dict) or set(value) != keys:
        raise ProjectError(f"--design: visual {name} states exactly {', '.join(sorted(keys))}")
    box = _sample(value["box"], parent, name)
    if box is None:
        raise ProjectError(f"--design: visual {name} needs a text box")
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(f"--design: visual {name} alignment is left, center or right")
    style = value["typography"]
    problems = theme.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(f"--design: visual {name} typography: {'; '.join(problems)}")
    if "color" in style:
        raise ProjectError(f"--design: visual {name} colour is measured from its text box")
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: native visual text supports normal or bold weight and none or underline decoration")
    if style["transform"] != "none" or style["character_spacing"]:
        raise ProjectError("--design: dynamic visual text requires transform none and empty character_spacing")
    return {
        "box": box,
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
        **(
            {"background": _sample(value["background"], parent, f"{name} background"), "outline": _outline(value["outline"], parent, name)}
            if background
            else {}
        ),
    }


def _shadow(value: object, size=None):
    if value is False:
        return False
    if not isinstance(value, dict) or set(value) != SHADOW_KEYS:
        raise ProjectError(
            "--design: visual shadow is false when absent or uncertain; a visible shadow requires "
            "evidence, position, color, angle, blur, distance, spread and transparency"
        )
    evidence = _box(value["evidence"])
    if evidence is None or min(evidence) < 0 or (size and (evidence[2] > size[0] or evidence[3] > size[1])):
        raise ProjectError("--design: shadow evidence must be a measured source box within the canvas")
    if value["position"] not in ("Outer", "Inner"):
        raise ProjectError("--design: shadow position is Outer or Inner")
    for key in ("angle", "blur", "distance", "spread", "transparency"):
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or number < 0:
            raise ProjectError(f"--design: shadow {key} must be a finite number zero or above")
    if value["angle"] > 360 or value["transparency"] >= 100:
        raise ProjectError("--design: shadow angle is zero to 360 and transparency is zero to less than 100; use false for an invisible shadow")
    if not isinstance(value["color"], str):
        raise ProjectError("--design: shadow color must be a ruler-reviewed #RRGGBB colour")
    try:
        color = shades.hex_colour(shades.parse_colour(value["color"]))
    except ProjectError as error:
        raise ProjectError(f"--design: shadow color: {error}") from None
    return {**value, "evidence": list(evidence), "color": color}


def _shadow_properties(value: object) -> dict:
    if value is False:
        return {"show": False}
    return {
        "show": True,
        "preset": "Custom",
        "position": value["position"],
        "color": {"solid": value["color"]},
        "angle": value["angle"],
        "shadowBlur": value["blur"],
        "shadowDistance": value["distance"],
        "shadowSpread": value["spread"],
        "transparency": value["transparency"],
    }


def _surface(value: object, parent: tuple, size=None) -> dict:
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError("--design: visual surface states background, border, radius, shadow and padding")
    if any(type(value[key]) is not int or value[key] < 0 for key in ("radius", "padding")):
        raise ProjectError("--design: visual radius and padding are whole numbers zero or above")
    if value["radius"] > min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError("--design: visual radius must fit within its panel")
    return {
        "background": _sample(value["background"], parent, "background"),
        "border": _sample(value["border"], parent, "border"),
        **{key: value[key] for key in ("radius", "padding")},
        "shadow": _shadow(value["shadow"], size),
    }


def _chart(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != {"marks", "axis", "legend", "labels"}:
        raise ProjectError("--design: chart appearance states marks, axis, legend and labels")
    marks = value["marks"]
    if not isinstance(marks, dict) or set(marks) != {"transparency", "border", "gradient"}:
        raise ProjectError("--design: chart marks state transparency, border and gradient")
    transparency = marks["transparency"]
    if type(transparency) not in (int, float) or not math.isfinite(transparency) or not 0 <= transparency <= 100:
        raise ProjectError("--design: chart mark transparency must be a number from zero to 100")
    if any(type(marks[key]) is not bool for key in ("border", "gradient")):
        raise ProjectError("--design: chart mark border and gradient are true or false")
    found = {"marks": dict(marks)}
    for key in ("axis", "legend", "labels"):
        role = value[key]
        if role is None:
            found[key] = None
            continue
        if key == "axis":
            found[key] = _role(role, parent, key)
            continue
        positions = LEGEND_POSITIONS if key == "legend" else LABEL_POSITIONS
        optional = {"binding"} if key == "legend" else set()
        if not isinstance(role, dict) or set(role) - optional != ROLE_KEYS | {"position"} or role["position"] not in positions:
            raise ProjectError(f"--design: chart {key} states box, alignment, typography and position from {', '.join(positions)}")
        found[key] = {**_role({name: role[name] for name in ROLE_KEYS}, parent, key), "position": role["position"]}
        if "binding" in role:
            if role["binding"] not in slots.LEGEND_BINDINGS:
                raise ProjectError(f"--design: legend binding must be one of {', '.join(slots.LEGEND_BINDINGS)}")
            found[key]["binding"] = role["binding"]
    return found


def _outline(value: object, parent: tuple, name: str) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"edges", "color", "width"}:
        raise ProjectError(f"--design: {name} outline states edges, color sample and width, or null when absent")
    edges = value["edges"]
    supported = ("top", "bottom", "left", "right")
    if not isinstance(edges, list) or not edges or any(edge not in supported for edge in edges) or len(set(edges)) != len(edges):
        raise ProjectError("--design: outline edges are a nonempty unique list of top, bottom, left and right")
    width = value["width"]
    if type(width) not in (int, float) or not math.isfinite(width) or width <= 0:
        raise ProjectError("--design: a visible outline width is a finite number above zero")
    sample = _sample(value["color"], parent, f"{name} outline color")
    if sample is None:
        raise ProjectError("--design: a visible outline requires a color sample box")
    return {"edges": [edge for edge in supported if edge in edges], "color": sample, "width": width}


def _columns(value: object, parent: tuple) -> list[dict]:
    if not isinstance(value, list):
        raise ProjectError("--design: grid columns is a list of displayed field indexes, types and optional data bars")
    found = {}
    for item in value:
        if not isinstance(item, dict) or set(item) != {"index", "type", "databars"}:
            raise ProjectError("--design: each grid column states index, type and databars")
        index, kind = item["index"], item["type"]
        if type(index) is not int or index < 0 or index in found:
            raise ProjectError("--design: grid column indexes are unique whole numbers zero or above in displayed field order")
        if kind not in ("text", "number", "date"):
            raise ProjectError("--design: grid column type is text, number or date")
        bars = item["databars"]
        if bars is not None:
            if kind != "number":
                raise ProjectError("--design: data bars require a numeric grid column")
            if not isinstance(bars, dict) or set(bars) != {"positive", "negative", "axis", "hide_text", "reverse"}:
                raise ProjectError("--design: column data bars state positive, negative and axis samples, hide_text and reverse")
            if any(type(bars[key]) is not bool for key in ("hide_text", "reverse")):
                raise ProjectError("--design: column data-bar hide_text and reverse are true or false")
            positive = _sample(bars["positive"], parent, "positive data bar")
            if positive is None:
                raise ProjectError("--design: data bars require a positive color sample")
            bars = {
                "positive": positive,
                **{key: _sample(bars[key], parent, f"data-bar {key}") for key in ("negative", "axis")},
                **{key: bars[key] for key in ("hide_text", "reverse")},
            }
        found[index] = {"index": index, "type": kind, "databars": bars}
    return [found[index] for index in sorted(found)]


def _grid(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != {"header", "values", "alternate", "total", "lines", "heatmap", "columns"}:
        raise ProjectError("--design: grid appearance states header, values, alternate, total, lines, heatmap and columns")
    if type(value["heatmap"]) is not bool:
        raise ProjectError("--design: grid heatmap is true or false")
    lines = value["lines"]
    if not isinstance(lines, dict) or set(lines) != {"horizontal", "vertical", "width"}:
        raise ProjectError("--design: grid lines state horizontal and vertical sample boxes or null, and width")
    width = lines["width"]
    if type(width) not in (int, float) or not math.isfinite(width) or width < 0:
        raise ProjectError("--design: grid line width must be a number zero or above")
    return {
        **{key: _role(value[key], parent, key, True) for key in ("header", "values")},
        "alternate": _sample(value["alternate"], parent, "alternate"),
        "total": _role(value["total"], parent, "total", True) if value["total"] is not None else None,
        "lines": {"width": width, **{key: _sample(lines[key], parent, f"{key} line") for key in ("horizontal", "vertical")}},
        "heatmap": value["heatmap"],
        "columns": _columns(value["columns"], parent),
    }


def _definition(visual: str, registry: dict | None, authoring: dict | None) -> dict:
    native = (registry or {}).get(visual, {}).get("visual")
    definition = (authoring or {}).get(native)
    if not isinstance(definition, dict):
        raise ProjectError("--design: named appearance requires the selected visual's installed YAML authoring definition")
    return definition


def _appearance(chosen: dict, registry: dict | None, authoring: dict | None) -> dict:
    values = chosen.get("appearance", {})
    if not isinstance(values, dict):
        raise ProjectError("--design: visual appearance maps named slot ids to control values")
    if not values:
        return {"objects": {}, "container": {}}
    try:
        return native_authoring.materialize(_definition(chosen["visual"], registry, authoring), values, context=chosen)
    except SpecError as error:
        raise ProjectError(f"--design: {error}") from None


def validate(entry: dict, given: object, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured chart-area layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for chart-area is a list of complete per-panel designs")
    boxes = [tuple(item["box"]) for item in _elements(entry)]
    found = {}
    for item in given:
        if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - {"appearance", "preview_component", "unrepresented"}:
            raise ProjectError(f"--design: each visual states {', '.join(sorted(CHOICE_KEYS))}, with optional appearance")
        box = _box(item["box"])
        if box is None or box not in boxes or box in found:
            why = "named twice" if box in found else f"not one of {sorted(map(list, boxes))}"
            raise ProjectError(f"--design: each visual box must name one unique current measured panel: {item['box']} is {why}")
        kind = item["kind"]
        if kind not in ("chart", "grid", "plain"):
            raise ProjectError("--design: visual kind is chart, grid or plain")
        visual = item["visual"]
        if not isinstance(visual, str) or not visual.strip():
            raise ProjectError("--design: visual names an exact kind from visual_kinds")
        if registry is not None and (visual not in registry or registry[visual].get("style") != kind):
            raise ProjectError(f"--design: visual {visual!r} must name a catalog visual kind in the {kind} family")
        if not isinstance(item["palette"], list):
            raise ProjectError("--design: panel palette is an ordered list of source sample boxes; [] deliberately retains the global palette")
        palette = [_sample(sample, box, "palette") for sample in item["palette"]]
        if any(sample is None for sample in palette):
            raise ProjectError("--design: every panel palette entry requires a source sample box")
        if kind == "grid" and palette:
            raise ProjectError("--design: grids record conditional-formatting colors on their columns, and palette is []")
        for other in ("chart", "grid"):
            if other != kind and item[other] is not None:
                raise ProjectError(f"--design: a {kind} panel states {other} as null")
        found[box] = {
            "box": list(box),
            "kind": kind,
            "visual": visual,
            "palette": palette,
            "surface": _surface(item["surface"], box, entry.get("size")),
            **{key: _role(item[key], box, key) if item[key] is not None else None for key in ("title", "subtitle")},
            "chart": _chart(item["chart"], box) if kind == "chart" else None,
            "grid": _grid(item["grid"], box) if kind == "grid" else None,
        }
        if "preview_component" in item:
            pin = item["preview_component"]
            if (
                not isinstance(pin, str)
                or not pin.strip()
                or (registry is not None and (pin not in registry or registry[pin]["visual"] != registry[visual]["visual"]))
            ):
                raise ProjectError("--design: preview_component must name a catalog component for the selected native visual")
            found[box]["preview_component"] = pin
        if "unrepresented" in item:
            problems = slots.appearance_gaps(item["unrepresented"], "--design")
            if problems:
                raise ProjectError("; ".join(problems))
            found[box]["unrepresented"] = [
                {"feature": gap["feature"].strip(), "box": _sample(gap["box"], box, "unrepresented feature")} for gap in item["unrepresented"]
            ]
        if "appearance" in item:
            found[box]["appearance"] = deepcopy(item["appearance"])
            _appearance(found[box], registry, authoring)
            if not found[box]["appearance"]:
                found[box].pop("appearance")
        if registry is not None:
            chosen = found[box]
            chart, grid = chosen["chart"], chosen["grid"]
            effects = {
                "visual": visual,
                "gradient": chart["marks"]["gradient"] if chart else False,
                "heatmap": grid["heatmap"] if grid else False,
                "databars": [column for column in grid["columns"] if column["databars"] is not None] if grid else [],
                "objects": {"labels": [{"properties": {"labelPosition": chart["labels"]["position"]}}]} if chart and chart["labels"] else {},
            }
            problems = theme.visual_effect_problems(effects, registry)
            if problems:
                raise ProjectError("--design: " + "; ".join(problems))
    if set(found) != set(boxes):
        raise ProjectError("--design: state every current visual panel exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict, registry: dict | None = None) -> dict:
    measured = _elements(entry)
    return {
        "value": [
            {"box": list(item["box"]), **dict.fromkeys(("kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid")), "appearance": {}}
            for item in measured
        ],
        "candidates": measured,
        "uncertainties": ["visual_design"],
        **(
            {
                "visual_kinds": {
                    name: {"family": item["style"], "native": item["visual"], "options": sorted(theme.visual_options(item))} for name, item in registry.items()
                }
            }
            if registry is not None
            else {}
        ),
    }


def observations(definition: dict, guidance: list[dict]) -> list[dict]:
    result = []
    for observation in guidance:
        if observation.get("requires_slot") and observation["requires_slot"] not in definition.get("slots", {}):
            continue
        controls = {}
        for name, keys in observation["controls"].items():
            slot = definition.get("slots", {}).get(name, {})
            properties = slot.get("properties", {})
            allowed = slot.get("native_properties", properties)
            selected = {key: properties[key]["type"] for key in keys if key in properties and key in allowed}
            if selected:
                controls[name] = selected
        if controls:
            result.append({"observe": observation["observe"], "appearance_controls": controls})
    return result


def fingerprint(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> str:
    measured = [{key: item[key] for key in ("box", "fill", "around", "outline", "ink", "marks", "parts") if key in item} for item in _elements(entry)]
    source = {"design": entry.get("design"), "elements": measured}
    named = [item for item in entry.get("design") or [] if isinstance(item, dict) and item.get("appearance")]
    if named:
        source["authoring"] = [
            {
                "visual": item["visual"],
                "slots": {name: _definition(item["visual"], registry, authoring)["slots"][name] for name in item["appearance"]},
            }
            for item in named
        ]
    if authoring is not None:
        source["native_formatting"] = [
            {
                "visual": item["visual"],
                "objects": native_authoring.native_capabilities(_definition(item["visual"], registry, authoring)),
                "container": native_authoring.native_capabilities(_definition(item["visual"], registry, authoring), "visualContainerObjects"),
            }
            for item in entry.get("design") or []
            if isinstance(item, dict) and isinstance(item.get("visual"), str)
        ]
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict, registry: dict | None = None, authoring: dict | None = None) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = validate(entry, entry.get("design"), registry, authoring)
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
        if not isinstance(item, dict) or set(item) != {"box", "style"} or _box(item["box"]) not in expected:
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
        if not isinstance(palette, list) or len(palette) != len(original["palette"]) or any(not theme._colour(color) for color in palette):
            out.append("compiled panel palette must contain the measured colors for every reviewed sample")
        out += _databar_problems(style["databars"], original["grid"])
        for key in ("gradient", "heatmap"):
            expected_flag = (
                original["chart"]["marks"][key] if key == "gradient" and original["chart"] else original["grid"].get(key, False) if original["grid"] else False
            )
            if type(style[key]) is not bool or style[key] != expected_flag:
                out.append(f"compiled visual {key} must retain its interpreted choice")
        for part in ("objects", "container"):
            out += theme._object_problems(f"visual.{part}", style[part])
        explicit = _appearance(original, registry, authoring)
        for part in ("objects", "container"):
            actual = style[part] if isinstance(style[part], dict) else {}
            for group, entries in explicit[part].items():
                for wanted in entries:
                    held = next((item for item in actual.get(group, []) if item.get("selector") == wanted.get("selector")), {})
                    if any(held.get("properties", {}).get(key) != value for key, value in wanted["properties"].items()):
                        out.append("compiled visual appearance must retain its reviewed named slot values")
        shadow = {"dropShadow": _entry(_shadow_properties(original["surface"]["shadow"]))}
        for group, entries in explicit["container"].items():
            pbir.merge_entries(shadow, group, deepcopy(entries))
        if isinstance(style["container"], dict) and style["container"].get("dropShadow") != shadow["dropShadow"]:
            out.append("compiled visual shadow must retain its reviewed settings")
    if seen != set(expected):
        out.append("visual styles must cover exactly the current visual panels")
    return out


def _colour(layer, box: list, glyph: bool = False) -> str:
    look = elements.look(layer, tuple(box))
    return look.get("ink", look["fill"]) if glyph else look["fill"]


def _entry(properties: dict) -> list[dict]:
    return [{"properties": properties}]


def _text(role: dict, layer, colour: str = "fontColor") -> dict:
    style = role["typography"]
    return {
        "fontFamily": style["fontFamily"],
        "fontSize": pbir.points(style["fontSize"]),
        colour: {"solid": _colour(layer, role["box"], True)},
        "bold": style["fontWeight"] == "bold",
        "italic": style["fontStyle"] in ("italic", "oblique"),
        "underline": style["textDecoration"] == "underline",
    }


def _background(role: dict, layer, panel: list | None) -> dict:
    sample = role["background"] if role["background"] is not None else panel or role["box"]
    return {"backColor": {"solid": _colour(layer, sample)}}


def _container(chosen: dict, layer) -> dict:
    surface = chosen["surface"]
    shadow = _shadow(surface["shadow"], layer.size)
    out = {
        "background": _entry(
            {
                "show": surface["background"] is not None,
                "transparency": 0,
                **({"color": {"solid": _colour(layer, surface["background"])}} if surface["background"] else {}),
            }
        ),
        "border": _entry(
            {
                "show": surface["border"] is not None,
                "radius": surface["radius"],
                **({"color": {"solid": _colour(layer, surface["border"])}} if surface["border"] else {}),
            }
        ),
        "dropShadow": _entry(_shadow_properties(shadow)),
        "padding": [{"properties": dict.fromkeys(("left", "top", "right", "bottom"), surface["padding"]), "selector": {"id": "default"}}],
    }
    for name, key in (("title", "title"), ("subtitle", "subTitle")):
        role = chosen[name]
        out[key] = _entry({"show": role is not None, **({**_text(role, layer), "alignment": role["alignment"]} if role else {})})
    return out


def _unreadable(ink: str, surface: str) -> bool:
    return shades.colour_distance(shades.parse_colour(ink), shades.parse_colour(surface)) <= constants.CONTENT_TOLERANCE


def _chart_objects(chosen: dict, layer) -> dict:
    chart = chosen["chart"]
    marks = chart["marks"]
    out = {"dataPoint": _entry({"fillTransparency": marks["transparency"], "borderShow": marks["border"], "borderColorMatchFill": True})}
    for name, groups, colour in (
        ("axis", ("categoryAxis", "valueAxis"), "labelColor"),
        ("legend", ("legend",), "labelColor"),
        ("labels", ("labels",), "color"),
    ):
        role = chart[name]
        properties = {"show": role is not None, **(_text(role, layer, colour) if role else {})}
        if name == "labels" and role:
            properties["horizontalAlignment"] = role["alignment"]
            properties["labelPosition"] = role["position"]
            if not role["position"].startswith(INSIDE) and _unreadable(properties[colour]["solid"], elements.look(layer, tuple(chosen["box"]))["fill"]):
                del properties[colour]
        if name == "legend" and role:
            properties["position"] = role["position"]
        for group in groups:
            out[group] = _entry(dict(properties))
    return out


def _outline_properties(value: dict | None, layer) -> dict:
    if value is None:
        return {"outlineStyle": 0, "outlineWeight": 0}
    return {
        "outlineStyle": sum(OUTLINE_BITS[edge] for edge in value["edges"]),
        "outlineColor": {"solid": _colour(layer, value["color"])},
        "outlineWeight": value["width"],
    }


def _databars(grid: dict, layer) -> list[dict]:
    return [
        {
            "index": column["index"],
            "type": column["type"],
            **{key: _colour(layer, bars[key]) if bars[key] else None for key in ("positive", "negative", "axis")},
            **{key: bars[key] for key in ("hide_text", "reverse")},
        }
        for column in grid["columns"]
        if (bars := column["databars"]) is not None
    ]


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
            if (column["databars"][key] is None) != (item[key] is None) or (item[key] is not None and not theme._colour(item[key])):
                out.append("compiled data-bar colors must retain every reviewed sample")
        for key in ("hide_text", "reverse"):
            if type(item[key]) is not bool or item[key] != column["databars"][key]:
                out.append("compiled data bars must retain their reviewed flags")
    return out


def _grid_objects(chosen: dict, layer) -> dict:
    grid = chosen["grid"]
    header, values, total = grid["header"], grid["values"], grid["total"]
    panel = chosen["surface"]["background"]
    value_properties = {**_text(values, layer), **_background(values, layer, panel), **_outline_properties(values["outline"], layer)}
    value_properties["backColorPrimary"] = value_properties["backColor"]
    value_properties["backColorSecondary"] = {"solid": _colour(layer, grid["alternate"])} if grid["alternate"] else value_properties["backColor"]
    out = {
        "columnHeaders": _entry(
            {
                **_text(header, layer),
                **_background(header, layer, panel),
                **_outline_properties(header["outline"], layer),
                "alignment": header["alignment"].title(),
            }
        ),
        "values": _entry(value_properties),
        "rowHeaders": _entry(
            {
                **_text(values, layer),
                **_background(values, layer, panel),
                **_outline_properties(values["outline"], layer),
                "alignment": values["alignment"].title(),
            }
        ),
        "columnFormatting": _entry({"alignment": values["alignment"].title()}),
        "total": _entry(
            {
                "totals": total is not None,
                **(_outline_properties(total["outline"] if total else None, layer)),
                **({**_text(total, layer), **_background(total, layer, panel)} if total else {}),
            }
        ),
    }
    lines = {}
    for side, suffix in (("horizontal", "Horizontal"), ("vertical", "Vertical")):
        sample = grid["lines"][side]
        lines[f"grid{suffix}"] = sample is not None
        lines[f"grid{suffix}Weight"] = grid["lines"]["width"]
        if sample:
            lines[f"grid{suffix}Color"] = {"solid": _colour(layer, sample)}
    out["grid"] = _entry(lines)
    return out


def materialize(entry: dict, layer, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    result = []
    for chosen in validate(entry, entry.get("design"), registry, authoring):
        explicit = _appearance(chosen, registry, authoring)
        objects = _chart_objects(chosen, layer) if chosen["chart"] else _grid_objects(chosen, layer) if chosen["grid"] else {}
        container = _container(chosen, layer)
        definition = _definition(chosen["visual"], registry, authoring) if authoring is not None else None
        objects = native_authoring.native_objects(definition, objects)
        container = native_authoring.native_objects(definition, container, "visualContainerObjects")
        for part, target in (("objects", objects), ("container", container)):
            for group, entries in explicit[part].items():
                pbir.merge_entries(target, group, deepcopy(entries))
        result.append(
            {
                "box": chosen["box"],
                "style": {
                    **{key: chosen[key] for key in ("preview_component", "unrepresented") if key in chosen},
                    **({"legend_binding": legend["binding"]} if (legend := (chosen["chart"] or {}).get("legend")) and "binding" in legend else {}),
                    "kind": chosen["kind"],
                    "visual": chosen["visual"],
                    "palette": [_colour(layer, sample) for sample in chosen["palette"]],
                    "objects": objects,
                    "container": container,
                    "gradient": chosen["chart"]["marks"]["gradient"] if chosen["chart"] else False,
                    "heatmap": chosen["grid"]["heatmap"] if chosen["grid"] else False,
                    "databars": _databars(chosen["grid"], layer) if chosen["grid"] else [],
                },
            }
        )
    return result
