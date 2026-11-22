import statistics
from itertools import pairwise

from ..... import config
from .....core.report import slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

CHOICE_KEYS = {"box", "mode", "field_type", "surface", "header", "items", "slider"}
ROLE_KEYS = {"box", "alignment", "typography"}
SURFACE_KEYS = {"background", "border", "radius", "shadow", "padding"}
RANGE_MODES = {"Between", "Before", "After"}
DATE_MODES = {"Relative", "RelativeTime", "RelativeDatePicker"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["slicers"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            found.setdefault(tuple(item["box"]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def as_box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _sample(value: object, parent: tuple, name: str) -> list:
    box = as_box(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(f"--design: slicer {name} box must lie inside its parent: {value} is not inside {list(parent)}")
    return list(box)


def _integer(value: object, name: str, maximum: int | None = None) -> int:
    if type(value) is not int or value < 0 or (maximum is not None and value > maximum):
        raise ProjectError(f"--design: slicer {name} must be a whole number zero or above that fits its box")
    return value


def resolved_mode(mode: object, modes: dict) -> tuple[str | None, bool]:
    if mode is not None and (not isinstance(mode, str) or mode not in modes):
        raise ProjectError(_messages()["mode"].format(modes=config.listed(modes)))
    value = modes.get(mode)
    if isinstance(value, dict):
        return value.get("mode"), value.get("visual") == "advancedSlicerVisual"
    return value, False


def _role(value: object, parent: tuple, name: str, advanced: bool) -> dict:
    if not isinstance(value, dict) or set(value) != ROLE_KEYS:
        raise ProjectError(_messages()["role_keys"].format(name=name))
    box = _sample(value["box"], parent, name)
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError(_messages()["alignment"].format(name=name))
    if not advanced and value["alignment"] != "left":
        raise ProjectError(f"--design: native slicer {name} supports left alignment only")
    style = value["typography"]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(_messages()["typography"].format(name=name, problems=config.listed(problems)))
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
    boxes = [tuple(item["box"]) for item in layer_elements(entry)]
    chosen = {}
    for item in given:
        if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - {"layout"}:
            raise ProjectError(_messages()["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
        box = as_box(item["box"])
        if box is None or box not in boxes or box in chosen:
            why = (
                _design_messages()["named_twice"]
                if box in chosen
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(_messages()["box"].format(box=item[_records()["element"]["box"]], why=why))
        native, advanced = resolved_mode(item["mode"], modes)
        field_type = item["field_type"]
        if field_type not in (None, "date", "number", "text"):
            raise ProjectError(_messages()["field_type"])
        if native in RANGE_MODES and field_type not in ("date", "number"):
            raise ProjectError("--design: range slicers require an interpreted date or number field_type")
        if native in DATE_MODES and field_type != "date":
            raise ProjectError("--design: relative and calendar slicers require an interpreted date field_type")
        surface = item["surface"]
        if not isinstance(surface, dict) or set(surface) != SURFACE_KEYS:
            raise ProjectError(_messages()["surface"])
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
            raise ProjectError(_messages()["items"])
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
                raise ProjectError(_messages()["tile_layout"])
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
    measured = layer_elements(entry)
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
