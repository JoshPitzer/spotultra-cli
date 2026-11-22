import hashlib
import json
from copy import deepcopy
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

from .... import config
from ....core.design import constants, shades
from ....core.report import navigation, slots
from ....core.report.template import text_runs as template_text_runs
from ....errors import ProjectError

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"
FILES = tuple(config.data(RECORDS_DIR, RECORDS_FILE)["stage_files"]["navigation"].values())


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["navigation"]


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _box(value):
    if isinstance(value, list) and len(value) == 4 and all(type(n) is int for n in value) and value[0] < value[2] and value[1] < value[3]:
        return tuple(value)
    return None


def _within(inner, outer):
    return inner is not None and outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _intersect(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _elements(entry):
    records = _records()
    box_key = records["element"]["box"]
    return {tuple(item[box_key]): item for region in entry.get(records["target"]["elements"], []) for item in region[records["element_group"]["items"]]}


def detailed(design):
    return isinstance(design, dict) and _records()["navigation_design"]["items"] in design


def measured_bounds(entry: dict, background) -> dict:
    boxes = list(_elements(entry))
    if len(boxes) < 2:
        return {}
    vertical = max(b[0] for b in boxes) < min(b[2] for b in boxes)
    horizontal = max(b[1] for b in boxes) < min(b[3] for b in boxes)
    if vertical == horizontal:
        return {}
    across, along = (0, 1) if vertical else (1, 0)
    boxes.sort(key=lambda b: b[along])
    if any(a[along + 2] > b[along] for a, b in pairwise(boxes)):
        return {}
    cross_limit, along_limit = background.size[across], background.size[along]
    centres = [(b[along] + b[along + 2]) // 2 for b in boxes]
    edges = [max(0, centres[0] - (centres[1] - centres[0]) // 2)]
    edges.extend((a + b) // 2 for a, b in pairwise(centres))
    edges.append(min(along_limit, centres[-1] + (centres[-1] - centres[-2]) // 2))
    runs = []
    for b, axis in zip(boxes, centres, strict=True):
        centre = (b[across] + b[across + 2]) // 2
        line = background.crop((0, axis, cross_limit, axis + 1) if vertical else (axis, 0, axis + 1, cross_limit)).convert("RGB")
        colour = line.getpixel((centre, 0) if vertical else (0, centre))
        values = shades.near_mask(line, colour, constants.CONTENT_TOLERANCE).tobytes()
        start = values.rfind(b"\x00", 0, centre) + 1
        end = values.find(b"\x00", centre + 1)
        runs.append((start, cross_limit if end < 0 else end))
    left, right = max(a for a, _ in runs), min(b for _, b in runs)
    if (left, right) == (0, cross_limit) or any(b[across] < left or b[across + 2] > right for b in boxes):
        return {}
    candidates = [[left, near, right, far] if vertical else [near, left, far, right] for near, far in pairwise(edges)]
    if not all(_within(b, candidate) for b, candidate in zip(boxes, candidates, strict=True)):
        return {}
    records = _records()
    keys, item_keys, orientations = records["navigation_bounds"], records["navigation_bounds_item"], records["orientations"]
    return {
        keys["orientation"]: orientations["vertical"] if vertical else orientations["horizontal"],
        keys["items"]: [{item_keys["element"]: list(b), item_keys["box"]: c} for b, c in zip(boxes, candidates, strict=True)],
    }


def proposal(entry: dict, samples: dict) -> dict:
    records = _records()
    keys, item_keys, label_keys, state_keys = records["navigation_design"], records["navigation_item"], records["navigation_label"], records["navigation_state"]
    bound_keys, group_keys, element_keys = records["navigation_bounds_item"], records["element_group"], records["element"]
    state_names = records["navigation_states"]
    items = []
    elements = _elements(entry)
    measured = {
        tuple(item[bound_keys["element"]]): item[bound_keys["box"]]
        for item in entry.get(records["target"]["navigation_bounds"], {}).get(records["navigation_bounds"]["items"], [])
    }
    for element in elements.values():
        box = element[element_keys["box"]]
        region = next(
            (
                group[group_keys["region"]]
                for group in entry[records["target"]["elements"]]
                if group_keys["region"] in group and element in group[group_keys["items"]]
            ),
            box,
        )
        items.append(
            {
                item_keys["element"]: box,
                item_keys["box"]: measured.get(tuple(box), list(region) if sum(_within(b, region) for b in elements) == 1 else None),
                item_keys["label"]: {label_keys["box"]: box, label_keys["alignment"]: None, label_keys["typography"]: None},
                item_keys["icon"]: None,
                item_keys["state"]: state_names["selected"] if samples[state_names["selected"]] == box else None,
            }
        )
    states = {}
    for state in (state_names["normal"], state_names["selected"]):
        sample = elements.get(tuple(samples[state] or ()), {})
        states[state] = {state_keys["fill"]: None, state_keys["ink"]: sample.get(element_keys["ink"]), state_keys["outline"]: None, state_keys["radius"]: 0}
    return {keys["items"]: items, keys["states"]: states, keys["surface"]: None}


def validate(entry: dict, design: dict) -> dict:
    records, messages = _records(), _messages()
    keys, item_keys, label_keys = records["navigation_design"], records["navigation_item"], records["navigation_label"]
    surface_keys, state_names = records["navigation_surface"], records["navigation_states"]
    if set(design) != {keys["items"], keys["states"], keys["surface"]} or not isinstance(design[keys["items"]], list) or not design[keys["items"]]:
        raise ProjectError(messages["keys"])
    size = entry.get(records["target"]["size"])
    if not size:
        raise ProjectError(messages["unrendered"])
    bounds = (0, 0, *size)
    items = {}
    elements = _elements(entry)
    occupied = []
    selected = None
    for item in design[keys["items"]]:
        if not isinstance(item, dict) or set(item) != {item_keys["element"], item_keys["box"], item_keys["state"], item_keys["label"], item_keys["icon"]}:
            raise ProjectError(messages["item_keys"])
        source, box = _box(item[item_keys["element"]]), _box(item[item_keys["box"]])
        if source not in elements or source in items:
            raise ProjectError(messages["once"])
        if not _within(box, bounds) or not _within(source, box):
            raise ProjectError(messages["hit_box"].format(box=item[item_keys["box"]], element=item[item_keys["element"]]))
        if any(_intersect(box, other) for other in occupied):
            raise ProjectError(messages["overlap"])
        if item[item_keys["state"]] not in (state_names["normal"], state_names["selected"]) or (
            item[item_keys["state"]] == state_names["selected"] and selected is not None
        ):
            raise ProjectError(messages["state"])
        if item[item_keys["state"]] == state_names["selected"]:
            selected = box
        style = {"label": item[item_keys["label"]], "icon": item[item_keys["icon"]], "states": design[keys["states"]]}
        problems = navigation.problems(style, box)
        if item[item_keys["label"]] is not None and isinstance(item[item_keys["label"]], dict):
            problems += template_text_runs.text_run_problems(item[item_keys["label"]].get(label_keys["typography"]), require_typography=True)
        if problems:
            raise ProjectError(messages["problems"].format(problems=config.listed(problems)))
        occupied.append(box)
        items[source] = item
    if set(items) != set(elements):
        raise ProjectError(messages["every_item"])
    surface = design[keys["surface"]]
    if surface is not None:
        if not isinstance(surface, dict) or set(surface) != {surface_keys["box"], surface_keys["sample"]} or selected is None:
            raise ProjectError(messages["surface"])
        source, sample = _box(surface[surface_keys["box"]]), _box(surface[surface_keys["sample"]])
        if source != selected or not _within(sample, bounds) or _intersect(source, sample):
            raise ProjectError(messages["surface_box"])
    return deepcopy({**design, keys["items"]: [items[box] for box in slots.reading_order(list(items))]})


def compiled(design):
    records = _records()
    keys, item_keys = records["navigation_design"], records["navigation_item"]
    return [
        {
            "box": item[item_keys["box"]],
            "style": {
                "label": item[item_keys["label"]],
                "icon": item[item_keys["icon"]],
                "states": design[keys["states"]],
                **({"selected_asset": records["stage_files"]["navigation"]["marker"]} if design[keys["surface"]] else {}),
            },
        }
        for item in design[keys["items"]]
    ]


def assets(design, background):
    records = _records()
    surface, surface_keys = records["navigation_design"]["surface"], records["navigation_surface"]
    if not design[surface]:
        return {}
    source, sample = (tuple(design[surface][name]) for name in (surface_keys["box"], surface_keys["sample"]))
    patch, replacement = background.crop(source).convert("RGB"), background.crop(sample).convert("RGB")
    if replacement.size != patch.size:
        if any(high - low > constants.CONTENT_TOLERANCE for low, high in replacement.getextrema()):
            raise ProjectError(_messages()["uniform_sample"])
        replacement = Image.new("RGB", patch.size, tuple(ImageStat.Stat(replacement).median))
    alpha = _distance(patch, replacement).point(lambda value: 255 if value else 0)
    if not alpha.getbbox():
        raise ProjectError(_messages()["identical"])
    marker = patch.convert("RGBA")
    marker.putalpha(alpha)
    neutral = background.copy()
    neutral.paste(replacement, source)
    views = records["stage_files"]["navigation"]
    return {views["neutral"]: neutral, views["marker"]: marker}


def _distance(first, second):
    red, green, blue = ImageChops.difference(first, second).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def _ink_mask(canvas, background, box, state):
    keys = _records()["navigation_state"]
    crop = canvas.crop(box).convert("RGB")
    backing = Image.new("RGB", crop.size, state[keys["fill"]]) if state[keys["fill"]] else background.crop(box).convert("RGB")
    difference = _distance(crop, backing).tobytes()
    contrast = _distance(Image.new("RGB", crop.size, state[keys["ink"]]), backing).tobytes()
    coverage = bytes(min(255, round(255 * delta / max(span, 1))) for delta, span in zip(difference, contrast, strict=True))
    return Image.frombytes("L", crop.size, coverage)


def preview_images(design, canvas, background):
    records = _records()
    keys, item_keys, state_keys, state_names = (
        records["navigation_design"],
        records["navigation_item"],
        records["navigation_state"],
        records["navigation_states"],
    )
    box_key = item_keys["box"]
    children = ((item_keys["label"], records["navigation_label"]), (item_keys["icon"], records["navigation_icon"]))
    views = records["stage_files"]["navigation"]
    files = assets(design, background)
    items = design[keys["items"]]
    area = (min(i[box_key][0] for i in items), min(i[box_key][1] for i in items), max(i[box_key][2] for i in items), max(i[box_key][3] for i in items))
    current = next((i for i, item in enumerate(items) if item[item_keys["state"]] == state_names["selected"]), 0)
    for filename, chosen in ((views["first_view"], current), (views["next_view"], (current + 1) % len(items) if len(items) > 1 else None)):
        view = files.get(views["neutral"], background).copy().convert("RGBA")
        for index, item in enumerate(items):
            was = design[keys["states"]][item[item_keys["state"]]]
            state = design[keys["states"]][state_names["selected"] if index == chosen else state_names["normal"]]
            left, top, right, bottom = item[box_key]
            fill = state[state_keys["fill"]]
            if index == chosen and views["marker"] in files:
                view.alpha_composite(files[views["marker"]].resize((right - left, bottom - top)), (left, top))
                fill = None
            if fill or state[state_keys["outline"]]:
                ImageDraw.Draw(view).rounded_rectangle(
                    [left, top, right - 1, bottom - 1], radius=state[state_keys["radius"]], fill=fill, outline=state[state_keys["outline"]]
                )
            for role, child_keys in children:
                child = item[role]
                if child:
                    box = tuple(child[child_keys["box"]])
                    mask = _ink_mask(canvas, background, box, was)
                    view.paste(Image.new("RGBA", mask.size, state[state_keys["ink"]]), box[:2], mask)
        files[filename] = view.crop(area)
    return files


def digest(design):
    return hashlib.sha256(json.dumps(design, sort_keys=True).encode()).hexdigest()


def review_problems(stage: Path, entry: dict):
    records, messages = _records(), _messages()
    keys = records["target"]
    design = entry.get(keys["design"])
    if not detailed(design):
        return []
    files = entry.get(keys["navigation_files"], {})
    views = records["stage_files"]["navigation"]
    names = {views["first_view"], views["next_view"]} | ({views["neutral"], views["marker"]} if design[records["navigation_design"]["surface"]] else set())
    if not isinstance(files, dict) or set(files) != names or entry.get(keys["navigation_source"]) != digest(design):
        return [messages["views"]]
    for name in names:
        path = stage / name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != files[name]:
            return [messages["view_file"].format(name=name)]
    return []
