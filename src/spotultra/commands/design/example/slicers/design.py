import statistics
from itertools import pairwise

from ..... import config, datafiles
from .....core.design import constants
from .....core.report import pbir, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

CHOICE_KEYS = {config.data(*datafiles.EXAMPLE_RECORDS)["slicer_design"][name] for name in ("box", "mode", "field_type", "surface", "header", "items", "slider")}
ROLE_KEYS = set(config.data(*datafiles.EXAMPLE_RECORDS)["slicer_role"].values())
SURFACE_KEYS = set(config.data(*datafiles.EXAMPLE_RECORDS)["slicer_surface"].values())
RANGE_MODES = set(pbir.names()["slicer_mode_values"]["range_cased"])
DATE_MODES = set(pbir.names()["slicer_mode_values"]["relative_cased"])


def records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["slicers"]


def _design_messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    keys = records()
    found = {}
    for region in entry.get(keys["target"]["elements"], []):
        for item in region[keys["element_group"]["items"]]:
            found.setdefault(tuple(item[keys["element"]["box"]]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def as_box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _sample(value: object, parent: tuple, name: str) -> list:
    box = as_box(value)
    if box is None or not (parent[0] <= box[0] < box[2] <= parent[2] and parent[1] <= box[1] < box[3] <= parent[3]):
        raise ProjectError(messages()["sample_box"].format(name=name, value=value, parent=list(parent)))
    return list(box)


def _integer(value: object, name: str, maximum: int | None = None) -> int:
    if type(value) is not int or value < 0 or (maximum is not None and value > maximum):
        raise ProjectError(messages()["whole_number"].format(name=name))
    return value


def resolved_mode(mode: object, modes: dict) -> tuple[str | None, bool]:
    if mode is not None and (not isinstance(mode, str) or mode not in modes):
        raise ProjectError(messages()["mode"].format(modes=config.listed(modes)))
    value = modes.get(mode)
    if isinstance(value, dict):
        return value.get("mode"), value.get("visual") == pbir.names()["visual_types"]["advanced_slicer"]
    return value, False


def _role(value: object, parent: tuple, name: str, advanced: bool) -> dict:
    keys, texts, vocab = records()["slicer_role"], messages(), pbir.names()
    style_keys, named, aligned = vocab["text_style"], vocab["text_style_values"], vocab["alignment_values"]
    if not isinstance(value, dict) or set(value) != ROLE_KEYS:
        raise ProjectError(texts["role_keys"].format(name=name))
    box = _sample(value[keys["box"]], parent, name)
    if value[keys["alignment"]] not in aligned.values():
        raise ProjectError(texts["alignment"].format(name=name))
    if not advanced and value[keys["alignment"]] != aligned["left"]:
        raise ProjectError(texts["native_alignment"].format(name=name))
    style = value[keys["typography"]]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(texts["typography"].format(name=name, problems=config.listed(problems)))
    if style_keys["color"] in style:
        raise ProjectError(texts["colour"].format(name=name))
    weights, decorations = (named["normal"], named["bold"]), (named["none"], named["underline"])
    if style[style_keys["font_weight"]] not in weights or style.get(style_keys["text_decoration"], named["none"]) not in decorations:
        raise ProjectError(texts["weight"])
    if style["transform"] != config.data(*datafiles.REPORT_PBIR)["text"]["transforms"]["none"] or style["character_spacing"]:
        raise ProjectError(texts["native_text"])
    return {
        keys["box"]: box,
        keys["alignment"]: value[keys["alignment"]],
        keys["typography"]: {style_keys["font_style"]: named["normal"], style_keys["text_decoration"]: named["none"], **style},
    }


def validate(entry: dict, given: object, modes: dict) -> list[dict]:
    keys, texts = records(), messages()
    choice, surface_keys, items_keys, slider_keys, layout_keys = (
        keys["slicer_design"],
        keys["slicer_surface"],
        keys["slicer_items"],
        keys["slicer_slider"],
        keys["slicer_layout"],
    )
    types = config.data(*datafiles.REPORT_SLOTS)["field_types"]
    if entry.get(keys["target"]["status"]) != keys["statuses"]["captured"]:
        raise ProjectError(texts["not_captured"])
    if not isinstance(given, list):
        raise ProjectError(texts["not_list"])
    boxes = [tuple(item[keys["element"]["box"]]) for item in layer_elements(entry)]
    chosen = {}
    for item in given:
        box, native, advanced, field_type = _choice_basics(item, choice, boxes, chosen, types, modes, texts)
        surface = _surface_choice(item, choice, surface_keys, box, texts)
        header = _role(item[choice["header"]], box, texts["header_name"], advanced) if item[choice["header"]] is not None else None
        items, slider, layout = _choice_parts(item, choice, items_keys, slider_keys, layout_keys, box, native, advanced, texts)
        chosen[box] = {
            choice["box"]: list(box),
            choice["mode"]: item[choice["mode"]],
            choice["field_type"]: field_type,
            choice["surface"]: surface,
            choice["header"]: header,
            choice["items"]: items,
            choice["slider"]: slider,
            **({choice["layout"]: dict(layout)} if advanced else {}),
        }
    if set(chosen) != set(boxes):
        raise ProjectError(texts["coverage"])
    return [chosen[box] for box in boxes]


def _choice_basics(item: object, choice: dict, boxes: list, chosen: dict, types: dict, modes: dict, texts: dict) -> tuple:
    if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - {choice["layout"]}:
        raise ProjectError(texts["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
    box = as_box(item[choice["box"]])
    if box is None or box not in boxes or box in chosen:
        why = (
            _design_messages()["named_twice"]
            if box in chosen
            else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
        )
        raise ProjectError(texts["box"].format(box=item[choice["box"]], why=why))
    native, advanced = resolved_mode(item[choice["mode"]], modes)
    field_type = item[choice["field_type"]]
    if field_type not in (None, *types.values()):
        raise ProjectError(texts["field_type"])
    if native in RANGE_MODES and field_type not in (types["date"], types["number"]):
        raise ProjectError(texts["range_field"])
    if native in DATE_MODES and field_type != types["date"]:
        raise ProjectError(texts["relative_field"])
    return box, native, advanced, field_type


def _surface_choice(item: dict, choice: dict, surface_keys: dict, box: tuple, texts: dict) -> dict:
    surface = item[choice["surface"]]
    if not isinstance(surface, dict) or set(surface) != SURFACE_KEYS:
        raise ProjectError(texts["surface"])
    if type(surface[surface_keys["shadow"]]) is not bool:
        raise ProjectError(texts["shadow"])
    surface = {
        **{
            surface_keys[name]: _sample(surface[surface_keys[name]], box, _design_messages()[shown]) if surface[surface_keys[name]] is not None else None
            for name, shown in (("background", "surface_background_name"), ("border", "surface_border_name"))
        },
        surface_keys["radius"]: _integer(surface[surface_keys["radius"]], texts["surface_radius"], min(box[2] - box[0], box[3] - box[1]) // 2),
        surface_keys["shadow"]: surface[surface_keys["shadow"]],
        surface_keys["padding"]: _integer(surface[surface_keys["padding"]], texts["surface_padding"], min(box[2] - box[0], box[3] - box[1]) // 2),
    }
    return surface


def _choice_parts(
    item: dict, choice: dict, items_keys: dict, slider_keys: dict, layout_keys: dict, box: tuple, native: str | None, advanced: bool, texts: dict
) -> tuple:
    items = item[choice["items"]]
    if not isinstance(items, dict) or set(items) != set(items_keys.values()):
        raise ProjectError(texts["items"])
    input_box = _sample(items[items_keys["box"]], box, texts["items_name"])
    radius = _integer(items[items_keys["radius"]], texts["input_radius"], min(input_box[2] - input_box[0], input_box[3] - input_box[1]) // 2)
    if not advanced and native != pbir.names()["slicer_mode_values"]["dropdown"] and radius:
        raise ProjectError(texts["input_corners"])
    items = {
        items_keys["box"]: input_box,
        items_keys["text"]: _role(items[items_keys["text"]], tuple(input_box), texts["value_name"], advanced),
        items_keys["radius"]: radius,
    }
    slider = item[choice["slider"]]
    if slider is not None:
        if native not in RANGE_MODES or not isinstance(slider, dict) or set(slider) != set(slider_keys.values()):
            raise ProjectError(texts["slider"])
        slider = {slider_keys["box"]: _sample(slider[slider_keys["box"]], box, texts["slider_name"])}
    layout = item.get(choice["layout"])
    if advanced:
        if not isinstance(layout, dict) or set(layout) != set(layout_keys.values()):
            raise ProjectError(texts["tile_layout"])
        for key in layout_keys.values():
            _integer(layout[key], texts["tile_name"].format(key=key))
        if not layout[layout_keys["rows"]] or not layout[layout_keys["columns"]]:
            raise ProjectError(texts["tile_zero"])
    elif choice["layout"] in item:
        raise ProjectError(texts["layout_mode"])
    return items, slider, layout


def suggest(entry: dict, modes: dict) -> dict:
    keys = records()
    choice, design = keys["design_choice"], keys["slicer_design"]
    tiles = pbir.names()["visual_types"]["advanced_slicer"]
    tile_mode = next((name for name, mode in modes.items() if isinstance(mode, dict) and mode.get("visual") == tiles), None)
    value = []
    measured = layer_elements(entry)
    for item in measured:
        layout = tile_layout(item)
        value.append(
            {
                design["box"]: list(item[keys["element"]["box"]]),
                design["mode"]: tile_mode if layout and tile_mode else None,
                design["field_type"]: None,
                design["surface"]: dict.fromkeys(keys["slicer_surface"].values()),
                design["header"]: None,
                design["items"]: dict.fromkeys(keys["slicer_items"].values()),
                design["slider"]: None,
                **({design["layout"]: layout} if layout and tile_mode else {}),
            }
        )
    return {choice["value"]: value, choice["candidates"]: measured, choice["uncertainties"]: ["slicer_design"]}


def tile_layout(element: dict) -> dict | None:
    keys, limits = records()["element"], config.data(*datafiles.EXAMPLE_DESIGN)["tile_layout"]
    shaped = [
        part[keys["box"]]
        for part in element.get(keys["parts"], [])
        if part.get(keys["outline"]) or not _close(part.get(keys["fill"]), element.get(keys["fill"]))
    ]
    groups = []
    for box in shaped:
        width, height = box[2] - box[0], box[3] - box[1]
        home = next(
            (
                group
                for group in groups
                if abs(width - (group[0][2] - group[0][0])) <= min(width, group[0][2] - group[0][0]) / limits["size_divisor"]
                and abs(height - (group[0][3] - group[0][1])) <= min(height, group[0][3] - group[0][1]) / limits["size_divisor"]
            ),
            None,
        )
        if home is None:
            groups.append([box])
        else:
            home.append(box)
    tiles = max(groups, key=len, default=[])
    if len(tiles) < limits["min_tiles"]:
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
    outer = element[keys["box"]]
    room = outer[2] - outer[0] - 2 * (left - outer[0]) + gap
    columns = max(max(map(len, rows)), round(room / (width + gap)))
    layout = records()["slicer_layout"]
    return {layout["rows"]: len(rows), layout["columns"]: columns, layout["gap"]: round(gap)}


def _close(first: str | None, second: str | None) -> bool:
    if not first or not second:
        return False
    return max(abs(int(first[index : index + 2], 16) - int(second[index : index + 2], 16)) for index in (1, 3, 5)) <= constants.CONTENT_TOLERANCE
