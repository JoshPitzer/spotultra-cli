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

FIRST_VIEW = "navigation-state-first.png"
NEXT_VIEW = "navigation-state-next.png"
NEUTRAL = "navigation-neutral-background.png"
MARKER = "navigation-selected-surface.png"
FILES = (FIRST_VIEW, NEXT_VIEW, NEUTRAL, MARKER)
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["navigation"]


def _box(value):
    if isinstance(value, list) and len(value) == 4 and all(type(n) is int for n in value) and value[0] < value[2] and value[1] < value[3]:
        return tuple(value)
    return None


def _within(inner, outer):
    return inner is not None and outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def _intersect(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _elements(entry):
    return {tuple(item["box"]): item for region in entry.get("elements", []) for item in region["items"]}


def detailed(design):
    return isinstance(design, dict) and "items" in design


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
    return {"orientation": "vertical" if vertical else "horizontal", "items": [{"element": list(b), "box": c} for b, c in zip(boxes, candidates, strict=True)]}


def proposal(entry: dict, samples: dict) -> dict:
    items = []
    elements = _elements(entry)
    measured = {tuple(item["element"]): item["box"] for item in entry.get("navigation_bounds", {}).get("items", [])}
    for element in elements.values():
        box = element["box"]
        region = next((group["region"] for group in entry["elements"] if "region" in group and element in group["items"]), box)
        items.append(
            {
                "element": box,
                "box": measured.get(tuple(box), list(region) if sum(_within(b, region) for b in elements) == 1 else None),
                "label": {"box": box, "alignment": None, "typography": None},
                "icon": None,
                "state": "selected" if samples["selected"] == box else None,
            }
        )
    states = {}
    for state in ("normal", "selected"):
        sample = elements.get(tuple(samples[state] or ()), {})
        states[state] = {"fill": None, "ink": sample.get("ink"), "outline": None, "radius": 0}
    return {"items": items, "states": states, "surface": None}


def validate(entry: dict, design: dict) -> dict:
    if set(design) != {"items", "states", "surface"} or not isinstance(design["items"], list) or not design["items"]:
        raise ProjectError("--design: navigation requires items, normal and selected states, and surface")
    size = entry.get("size")
    if not size:
        raise ProjectError("--design: render the measured navigation layer before choosing its items")
    bounds = (0, 0, *size)
    items = {}
    elements = _elements(entry)
    occupied = []
    selected = None
    for item in design["items"]:
        if not isinstance(item, dict) or set(item) != {"element", "box", "state", "label", "icon"}:
            raise ProjectError("--design: every navigation item states its measured element, hit box, state, label and icon")
        source, box = _box(item["element"]), _box(item["box"])
        if source not in elements or source in items:
            raise ProjectError("--design: each navigation element must be measured and interpreted once")
        if not _within(box, bounds) or not _within(source, box):
            where = f"hit box {item['box']} does not contain element {item['element']}"
            raise ProjectError(f"--design: each navigation hit box must be on the canvas and contain its measured element: {where}")
        if any(_intersect(box, other) for other in occupied):
            raise ProjectError("--design: navigation hit boxes overlap; measure separate clickable areas")
        if item["state"] not in ("normal", "selected") or (item["state"] == "selected" and selected is not None):
            raise ProjectError("--design: navigation items state normal or selected, with at most one selected item")
        if item["state"] == "selected":
            selected = box
        style = {key: item[key] for key in ("label", "icon")} | {"states": design["states"]}
        problems = navigation.problems(style, box)
        if item["label"] is not None and isinstance(item["label"], dict):
            problems += template_text_runs.text_run_problems(item["label"].get("typography"), require_typography=True)
        if problems:
            raise ProjectError(_messages()["problems"].format(problems=config.listed(problems)))
        occupied.append(box)
        items[source] = item
    if set(items) != set(elements):
        raise ProjectError("--design: include every measured navigation item exactly once")
    surface = design["surface"]
    if surface is not None:
        if not isinstance(surface, dict) or set(surface) != {"box", "sample"} or selected is None:
            raise ProjectError("--design: a selected surface requires a selected item, its box and a matching neutral background sample")
        source, sample = _box(surface["box"]), _box(surface["sample"])
        if source != selected or not _within(sample, bounds) or _intersect(source, sample):
            raise ProjectError("--design: match surface.box to the selected hit box and use a separate sample on the canvas")
    return deepcopy({**design, "items": [items[box] for box in slots.reading_order(list(items))]})


def compiled(design):
    return [
        {
            "box": item["box"],
            "style": {
                "label": item["label"],
                "icon": item["icon"],
                "states": design["states"],
                **({"selected_asset": MARKER} if design["surface"] else {}),
            },
        }
        for item in design["items"]
    ]


def assets(design, background):
    if not design["surface"]:
        return {}
    source, sample = (tuple(design["surface"][name]) for name in ("box", "sample"))
    patch, replacement = background.crop(source).convert("RGB"), background.crop(sample).convert("RGB")
    if replacement.size != patch.size:
        if any(high - low > constants.CONTENT_TOLERANCE for low, high in replacement.getextrema()):
            raise ProjectError("--design: choose a uniform neutral background sample or a same-size sample to retain its texture")
        replacement = Image.new("RGB", patch.size, tuple(ImageStat.Stat(replacement).median))
    alpha = _distance(patch, replacement).point(lambda value: 255 if value else 0)
    if not alpha.getbbox():
        raise ProjectError("--design: the selected and neutral background crops are identical; use surface null and the selected state fill")
    marker = patch.convert("RGBA")
    marker.putalpha(alpha)
    neutral = background.copy()
    neutral.paste(replacement, source)
    return {NEUTRAL: neutral, MARKER: marker}


def _distance(first, second):
    red, green, blue = ImageChops.difference(first, second).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def _ink_mask(canvas, background, box, state):
    crop = canvas.crop(box).convert("RGB")
    backing = Image.new("RGB", crop.size, state["fill"]) if state["fill"] else background.crop(box).convert("RGB")
    difference = _distance(crop, backing).tobytes()
    contrast = _distance(Image.new("RGB", crop.size, state["ink"]), backing).tobytes()
    coverage = bytes(min(255, round(255 * delta / max(span, 1))) for delta, span in zip(difference, contrast, strict=True))
    return Image.frombytes("L", crop.size, coverage)


def preview_images(design, canvas, background):
    files = assets(design, background)
    items = design["items"]
    area = (min(i["box"][0] for i in items), min(i["box"][1] for i in items), max(i["box"][2] for i in items), max(i["box"][3] for i in items))
    current = next((i for i, item in enumerate(items) if item["state"] == "selected"), 0)
    for filename, chosen in ((FIRST_VIEW, current), (NEXT_VIEW, (current + 1) % len(items) if len(items) > 1 else None)):
        view = files.get(NEUTRAL, background).copy().convert("RGBA")
        for index, item in enumerate(items):
            was = design["states"][item["state"]]
            state = design["states"]["selected" if index == chosen else "normal"]
            left, top, right, bottom = item["box"]
            fill = state["fill"]
            if index == chosen and MARKER in files:
                view.alpha_composite(files[MARKER].resize((right - left, bottom - top)), (left, top))
                fill = None
            if fill or state["outline"]:
                ImageDraw.Draw(view).rounded_rectangle([left, top, right - 1, bottom - 1], radius=state["radius"], fill=fill, outline=state["outline"])
            for role in ("label", "icon"):
                child = item[role]
                if child:
                    box = tuple(child["box"])
                    mask = _ink_mask(canvas, background, box, was)
                    view.paste(Image.new("RGBA", mask.size, state["ink"]), box[:2], mask)
        files[filename] = view.crop(area)
    return files


def digest(design):
    return hashlib.sha256(json.dumps(design, sort_keys=True).encode()).hexdigest()


def review_problems(stage: Path, entry: dict):
    design = entry.get("design")
    if not detailed(design):
        return []
    files = entry.get("navigation_files", {})
    names = {FIRST_VIEW, NEXT_VIEW} | ({NEUTRAL, MARKER} if design["surface"] else set())
    if not isinstance(files, dict) or set(files) != names or entry.get("navigation_source") != digest(design):
        return ["navigation state views are missing or stale"]
    for name in names:
        path = stage / name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != files[name]:
            return [f"navigation state file {name} is missing or stale"]
    return []
