import hashlib
import json
import statistics
from itertools import pairwise

from ..core.design import elements
from ..core.report import pbir, slots, theme
from ..errors import ProjectError

CHOICE_KEYS = {"box", "mode", "field_type", "surface", "header", "items", "slider"}
ROLE_KEYS = {"box", "alignment", "typography"}
SURFACE_KEYS = {"background", "border", "radius", "shadow", "padding"}
RANGE_MODES = {"Between", "Before", "After"}
DATE_MODES = {"Relative", "RelativeTime", "RelativeDatePicker"}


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


def _sample(value: object, parent: tuple, name: str) -> list:
    box = _box(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(f"--design: slicer {name} box must lie inside its parent: {value} is not inside {list(parent)}")
    return list(box)


def _integer(value: object, name: str, maximum: int | None = None) -> int:
    if type(value) is not int or value < 0 or (maximum is not None and value > maximum):
        raise ProjectError(f"--design: slicer {name} must be a whole number zero or above that fits its box")
    return value


def _mode(mode: object, modes: dict) -> tuple[str | None, bool]:
    if mode is not None and (not isinstance(mode, str) or mode not in modes):
        raise ProjectError(f"--design: slicer mode must name one of {', '.join(modes)}, or null to defer to the report")
    value = modes.get(mode)
    if isinstance(value, dict):
        return value.get("mode"), value.get("visual") == "advancedSlicerVisual"
    return value, False


def _role(value: object, parent: tuple, name: str, advanced: bool) -> dict:
    if not isinstance(value, dict) or set(value) != ROLE_KEYS:
        raise ProjectError(f"--design: slicer {name} states exactly box, alignment and typography")
    box = _sample(value["box"], parent, name)
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(f"--design: slicer {name} alignment must be left, center or right")
    if not advanced and value["alignment"] != "left":
        raise ProjectError(f"--design: native slicer {name} supports left alignment only")
    style = value["typography"]
    problems = theme.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(f"--design: slicer {name} typography: {'; '.join(problems)}")
    if "color" in style:
        raise ProjectError(f"--design: slicer {name} colour is measured from its glyph box; typography does not set color")
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: slicers support normal or bold weight and none or underline decoration")
    if style["transform"] != "none" or style["character_spacing"]:
        raise ProjectError("--design: native slicer text requires transform none and empty character_spacing")
    return {
        "box": box,
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
    }


def validate(entry: dict, given: object, modes: dict) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured slicers layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for slicers is a list of complete per-slicer designs")
    boxes = [tuple(item["box"]) for item in _elements(entry)]
    chosen = {}
    for item in given:
        if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - {"layout"}:
            raise ProjectError(f"--design: every slicer states {', '.join(sorted(CHOICE_KEYS))}, plus layout only for a tile mode")
        box = _box(item["box"])
        if box is None or box not in boxes or box in chosen:
            why = "named twice" if box in chosen else f"not one of {sorted(map(list, boxes))}"
            raise ProjectError(f"--design: each slicer box must name one unique current measured element: {item['box']} is {why}")
        native, advanced = _mode(item["mode"], modes)
        field_type = item["field_type"]
        if field_type not in (None, "date", "number", "text"):
            raise ProjectError("--design: slicer field_type must be date, number, text, or null to defer to the report")
        if native in RANGE_MODES and field_type not in ("date", "number"):
            raise ProjectError("--design: range slicers require an interpreted date or number field_type")
        if native in DATE_MODES and field_type != "date":
            raise ProjectError("--design: relative and calendar slicers require an interpreted date field_type")
        surface = item["surface"]
        if not isinstance(surface, dict) or set(surface) != SURFACE_KEYS:
            raise ProjectError("--design: slicer surface states background and border sample boxes or null, radius, shadow and padding")
        if type(surface["shadow"]) is not bool:
            raise ProjectError("--design: slicer surface shadow must be true or false")
        surface = {
            **{key: _sample(surface[key], box, key) if surface[key] is not None else None for key in ("background", "border")},
            "radius": _integer(surface["radius"], "surface radius", min(box[2] - box[0], box[3] - box[1]) // 2),
            "shadow": surface["shadow"],
            "padding": _integer(surface["padding"], "surface padding", min(box[2] - box[0], box[3] - box[1]) // 2),
        }
        header = _role(item["header"], box, "header", advanced) if item["header"] is not None else None
        items = item["items"]
        if not isinstance(items, dict) or set(items) != {"box", "text", "radius"}:
            raise ProjectError("--design: slicer items states its input box, text role and radius")
        input_box = _sample(items["box"], box, "items")
        radius = _integer(items["radius"], "input radius", min(input_box[2] - input_box[0], input_box[3] - input_box[1]) // 2)
        if not advanced and native != "Dropdown" and radius:
            raise ProjectError("--design: rounded input corners are supported only by dropdown and tile slicers")
        items = {"box": input_box, "text": _role(items["text"], tuple(input_box), "value", advanced), "radius": radius}
        slider = item["slider"]
        if slider is not None:
            if native not in RANGE_MODES or not isinstance(slider, dict) or set(slider) != {"box"}:
                raise ProjectError("--design: slider is null or a colour sample box for a range slicer")
            slider = {"box": _sample(slider["box"], box, "slider")}
        layout = item.get("layout")
        if advanced:
            if not isinstance(layout, dict) or set(layout) != {"rows", "columns", "gap"}:
                raise ProjectError("--design: a tile slicer needs layout with rows, columns and gap")
            for key in ("rows", "columns", "gap"):
                _integer(layout[key], f"tile {key}")
            if not layout["rows"] or not layout["columns"]:
                raise ProjectError("--design: tile rows and columns must be above zero")
        elif "layout" in item:
            raise ProjectError("--design: layout belongs only to a mode backed by advancedSlicerVisual")
        chosen[box] = {
            "box": list(box),
            "mode": item["mode"],
            "field_type": field_type,
            "surface": surface,
            "header": header,
            "items": items,
            "slider": slider,
            **({"layout": dict(layout)} if advanced else {}),
        }
    if set(chosen) != set(boxes):
        raise ProjectError("--design: state every current slicer element exactly once")
    return [chosen[box] for box in boxes]


def suggest(entry: dict, modes: dict) -> dict:
    tile_mode = next((name for name, mode in modes.items() if isinstance(mode, dict) and mode.get("visual") == "advancedSlicerVisual"), None)
    value = []
    measured = _elements(entry)
    for item in measured:
        layout = tile_layout(item)
        value.append(
            {
                "box": list(item["box"]),
                "mode": tile_mode if layout and tile_mode else None,
                "field_type": None,
                "surface": {"background": None, "border": None, "radius": None, "shadow": None, "padding": None},
                "header": None,
                "items": {"box": None, "text": None, "radius": None},
                "slider": None,
                **({"layout": layout} if layout and tile_mode else {}),
            }
        )
    return {"value": value, "candidates": measured, "uncertainties": ["slicer_design"]}


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in _elements(entry)
    ]
    return hashlib.sha256(json.dumps({"design": entry.get("design"), "elements": measured}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def problems(entry: dict, modes: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = validate(entry, entry.get("design"), modes)
    except ProjectError as error:
        return [str(error)]
    out = []
    if entry.get("slicer_styles_source") != fingerprint(entry):
        out.append("slicer styles are missing or stale for the current staged design")
    records = entry.get("slicer_styles")
    if not isinstance(records, list):
        return [*out, "slicer styles must be a list of measured boxes and compiled styles"]
    expected = {tuple(item["box"]): item for item in chosen}
    seen = set()
    for item in records:
        if not isinstance(item, dict) or set(item) != {"box", "style"} or _box(item["box"]) not in expected:
            out.append("slicer styles must name only current measured boxes")
            continue
        box = tuple(item["box"])
        if box in seen:
            out.append("slicer styles must name each element once")
        seen.add(box)
        style = item["style"]
        if not isinstance(style, dict) or not {"objects", "container"} <= set(style) or set(style) - set(slots.SLICER_KEYS):
            out.append(
                "each compiled slicer style contains objects, container, its interpreted mode and field_type, and a label when the header sits beside the input"
            )
            continue
        if any(style.get(key) != expected[box][key] for key in ("mode", "field_type")):
            out.append("slicer styles must preserve the interpreted mode and field_type")
        for part in ("objects", "container"):
            out += theme._object_problems(f"slicer.{part}", style[part])
    if seen != set(expected):
        out.append("slicer styles must cover exactly the current elements")
    return out


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    return [{"properties": properties, **({"selector": {"id": "default"}} if state else {})}]


def _colour(layer, box: list, *, stroke: bool = False) -> str:
    look = elements.look(layer, tuple(box))
    return look.get("outline", look.get("ink", look["fill"])) if stroke else look["fill"]


def _text(role: dict, layer, *, advanced: bool = False) -> dict:
    style = role["typography"]
    look = elements.look(layer, tuple(role["box"]))
    return {
        "fontFamily": style["fontFamily"],
        "fontSize" if advanced else "textSize": pbir.points(style["fontSize"]),
        "fontColor": {"solid": look.get("ink", look["fill"])},
        "bold": style["fontWeight"] == "bold",
        "italic": style["fontStyle"] in ("italic", "oblique"),
        "underline": style["textDecoration"] == "underline",
        **({"horizontalAlignment": role["alignment"]} if advanced else {}),
    }


def materialize(entry: dict, layer, modes: dict) -> list[dict]:
    found = []
    for chosen in validate(entry, entry.get("design"), modes):
        _, advanced = _mode(chosen["mode"], modes)
        surface, header, items = (chosen[key] for key in ("surface", "header", "items"))
        background = _colour(layer, surface["background"]) if surface["background"] else None
        border = _colour(layer, surface["border"], stroke=True) if surface["border"] else None
        container = {
            "background": _entry(
                {"show": background is not None, "transparency": 0 if background else 100, **({"color": {"solid": background}} if background else {})}
            ),
            "border": _entry({"show": border is not None, "radius": surface["radius"], **({"color": {"solid": border}} if border else {})}),
            "dropShadow": _entry({"show": surface["shadow"]}),
            "padding": _entry({side: surface["padding"] for side in ("left", "top", "right", "bottom")}),
            "title": _entry({"show": False}),
        }
        look = elements.look(layer, tuple(items["box"]))
        if advanced:
            radius, grid = items["radius"], chosen["layout"]
            objects = {
                "layout": _entry(
                    {"orientation": 2, "rowCount": grid["rows"], "columnCount": grid["columns"], "cellPadding": grid["gap"], "backgroundShow": False}
                ),
                "value": _entry(_text(items["text"], layer, advanced=True), state=True),
                "fillCustom": _entry({"show": True, "fillColor": {"solid": look["fill"]}, "transparency": 0}, state=True),
                "outline": _entry(
                    {"show": bool(look.get("outline")), **({"lineColor": {"solid": look["outline"]}} if look.get("outline") else {})}, state=True
                ),
                "shapeCustomRectangle": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            }
            if header:
                container["title"] = _entry(
                    {
                        "show": True,
                        **{("alignment" if key == "horizontalAlignment" else key): value for key, value in _text(header, layer, advanced=True).items()},
                    }
                )
        else:
            item_text = _text(items["text"], layer)
            objects = {
                "header": _entry(
                    {
                        "show": header is not None,
                        "outlineStyle": 0,
                        **({**_text(header, layer), "background": {"solid": _colour(layer, header["box"])}} if header else {}),
                    }
                ),
                "items": _entry({**item_text, "background": {"solid": look["fill"]}, "padding": 0}),
                "date": _entry({**item_text, "background": {"solid": look["fill"]}}),
                "numericInputStyle": _entry({**item_text, "background": {"solid": look["fill"]}}),
                "dropdown": _entry(
                    {
                        "borderRadius": items["radius"],
                        "borderIndividualCorners": False,
                        "iconColor": item_text["fontColor"],
                        **({"borderColor": {"solid": look["outline"]}} if look.get("outline") else {}),
                    }
                ),
                "general": _entry(
                    {"outlineWeight": 1 if look.get("outline") else 0, **({"outlineColor": {"solid": look["outline"]}} if look.get("outline") else {})}
                ),
                "slider": _entry({"show": chosen["slider"] is not None}),
            }
            if chosen["slider"]:
                colour = _colour(layer, chosen["slider"]["box"])
                objects["slider"] = _entry(
                    {"show": True, **{key: {"solid": colour} for key in ("color", "handleFillColor", "handleBorderColor", "secondaryLineColor")}}
                )
        label = None if advanced or not header or not _beside(header["box"], items["box"]) else _label(header, items, layer)
        if label:
            objects["header"] = _entry({"show": False})
        found.append(
            {
                "box": list(chosen["box"]),
                "style": {
                    **{key: chosen[key] for key in ("mode", "field_type") if chosen[key] is not None},
                    "objects": objects,
                    "container": container,
                    **({"label": label} if label else {}),
                },
            }
        )
    return found


def _beside(header: list, items: list) -> bool:
    return (header[2] <= items[0] or items[2] <= header[0]) and header[1] < items[3] and items[1] < header[3]


def _label(header: dict, items: dict, layer) -> dict:
    text, style = _text(header, layer), header["typography"]
    return {
        "box": list(header["box"]),
        "input": list(items["box"]),
        "style": {
            "fontFamily": style["fontFamily"],
            "fontSize": style["fontSize"],
            "color": text["fontColor"]["solid"],
            "fontWeight": style["fontWeight"],
            "fontStyle": style["fontStyle"],
            "textDecoration": style["textDecoration"],
            "alignment": header["alignment"],
        },
    }


def tile_layout(element: dict) -> dict | None:
    shaped = [part["box"] for part in element.get("parts", []) if part.get("outline") or not _close(part.get("fill"), element.get("fill"))]
    groups = []
    for box in shaped:
        width, height = box[2] - box[0], box[3] - box[1]
        home = next(
            (
                group
                for group in groups
                if abs(width - (group[0][2] - group[0][0])) <= min(width, group[0][2] - group[0][0]) / 4
                and abs(height - (group[0][3] - group[0][1])) <= min(height, group[0][3] - group[0][1]) / 4
            ),
            None,
        )
        if home is None:
            groups.append([box])
        else:
            home.append(box)
    tiles = max(groups, key=len, default=[])
    if len(tiles) < 2:
        return None
    rows = []
    for box in sorted(tiles, key=lambda item: (item[1], item[0])):
        home = next((row for row in rows if 2 * box[1] < row[0][1] + row[0][3] < 2 * box[3]), None)
        if home is None:
            rows.append([box])
        else:
            home.append(box)
    rows = [sorted(row) for row in rows]
    gaps = [after[0] - before[2] for row in rows for before, after in pairwise(row)]
    if not gaps:
        gaps = [after[0][1] - before[0][3] for before, after in pairwise(rows)]
    if not gaps or min(gaps) < 0:
        return None
    gap = statistics.median(gaps)
    width = statistics.median(box[2] - box[0] for box in tiles)
    left = min(box[0] for box in tiles)
    room = element["box"][2] - element["box"][0] - 2 * (left - element["box"][0]) + gap
    columns = max(max(map(len, rows)), round(room / (width + gap)))
    return {"rows": len(rows), "columns": columns, "gap": round(gap)}


def _close(first: str | None, second: str | None) -> bool:
    if not first or not second:
        return False
    return max(abs(int(first[index : index + 2], 16) - int(second[index : index + 2], 16)) for index in (1, 3, 5)) <= 18
