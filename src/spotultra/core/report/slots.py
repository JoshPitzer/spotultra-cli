from dataclasses import dataclass, field

from ... import config
from . import controls, figure_components, headers, navigation
from .layout import Box

MESSAGES_PATH = ("messages", "core", "report.yaml")
ROLES = ("header", "title", "subtitle", "navigation", "slicer", "figure", "visual", "control")
PANELS = ("figure", "visual")
PAGE_KEYS = {"slicer": "slicers", "figure": "figures", "visual": "visuals"}
UNPLACED = ("headline", "strip", "views", "open")
KEYS = ("role", "x", "y", "width", "height")
NUMBERS = KEYS[1:]
SLICER_KEYS = ("mode", "field_type", "objects", "container", "label")
SLICER_LABEL_KEYS = ("box", "input", "style")
FIGURE_KEYS = ("objects", "container", "label_text")
VISUAL_KEYS = ("kind", "visual", "palette", "objects", "container", "gradient", "heatmap", "databars", "preview_component", "legend_binding", "unrepresented")
LEGEND_BINDINGS = ("series", "measures", "category")
DATABAR_KEYS = ("index", "type", "positive", "negative", "axis", "hide_text", "reverse")
Region = tuple[int, int, int, int]


@dataclass(frozen=True)
class Slot:
    role: str
    box: Box
    slicer: dict = field(default_factory=dict)
    figure: dict = field(default_factory=dict)
    control: dict = field(default_factory=dict)
    visual: dict = field(default_factory=dict)
    header: dict = field(default_factory=dict)
    navigation: dict = field(default_factory=dict)


def read(entries: object) -> list[Slot]:
    return [
        Slot(
            str(e["role"]),
            Box(int(e["x"]), int(e["y"]), int(e["width"]), int(e["height"])),
            e.get("slicer") or {},
            e.get("figure") or {},
            e.get("control") or {},
            e.get("visual") or {},
            e.get("header") or {},
            e.get("navigation") or {},
        )
        for e in entries or []
    ]


def of(found: list[Slot], role: str) -> list[Slot]:
    return [slot for slot in found if slot.role == role]


def nested(slot: Slot, found: list[Slot]) -> list[Slot]:
    outer = slot.box
    return [
        other
        for other in found
        if other.role not in PANELS
        and 2 * outer.x <= 2 * other.box.x + other.box.width <= 2 * outer.right
        and 2 * outer.y <= 2 * other.box.y + other.box.height <= 2 * outer.bottom
    ]


def paint_order(boxes: list[Box], panels: list[int]) -> list[int]:
    ranks = list(range(len(boxes)))
    for panel in sorted(panels, key=lambda i: boxes[i].width * boxes[i].height):
        outer = boxes[panel]
        obscured = [
            i
            for i, inner in enumerate(boxes)
            if ranks[i] < ranks[panel]
            and inner != outer
            and outer.x <= inner.x
            and inner.right <= outer.right
            and outer.y <= inner.y
            and inner.bottom <= outer.bottom
        ]
        for child in sorted(obscured, key=ranks.__getitem__, reverse=True):
            ranks[panel], ranks[child] = ranks[child], ranks[panel]
    return ranks


def reserved(slot: Slot, inside: list[Slot]) -> dict[str, int]:
    outer = slot.box
    upper = [other for other in inside if 2 * other.box.y + other.box.height < 2 * outer.y + outer.height]
    lower = [other for other in inside if other not in upper]
    held = {
        "top": max((other.box.bottom + other.box.y - 2 * outer.y for other in upper), default=0),
        "bottom": max((2 * outer.bottom - other.box.y - other.box.bottom for other in lower), default=0),
    }
    spans = {"top": upper, "bottom": lower}
    wide = {side for side, row in spans.items() if row and 2 * (max(other.box.right for other in row) - min(other.box.x for other in row)) >= outer.width}
    return {side: depth for side, depth in held.items() if side in wide and 0 < depth < outer.height}


def problems(entries: object, canvas: dict) -> list[str]:
    if entries is None:
        return []
    if not isinstance(entries, list) or not entries:
        return ["`slots` must be a list of slots, each a role with its x, y, width and height; leave it out for a page carved into regions"]
    out: list[str] = []
    margin, right, bottom = int(canvas["margin"]), int(canvas["width"]) - int(canvas["margin"]), int(canvas["height"])
    for index, entry in enumerate(entries):
        where = f"`slots[{index}]`"
        if not isinstance(entry, dict) or not set(KEYS) <= set(entry) or set(entry) - {*KEYS, "slicer", "figure", "control", "visual", "header", "navigation"}:
            out.append(config.data(*MESSAGES_PATH)["slots"]["keys"].format(where=where, keys=config.listed(KEYS)))
            continue
        if entry["role"] not in ROLES:
            out.append(config.data(*MESSAGES_PATH)["slots"]["role"].format(where=where, role=entry["role"], roles=config.listed(ROLES)))
        if entry["role"] == "control" and "control" not in entry:
            out.append(f"{where}.control requires an interpreted staged control definition; record the controls design and regenerate the template")
        if entry["role"] == "header" and "header" not in entry:
            out.append(f"{where}.header requires an interpreted staged component definition; refine the header design and regenerate the template")
        if "navigation" in entry:
            if entry["role"] != "navigation":
                out.append(f"{where}.navigation belongs only to a navigation slot")
            outer = (
                (entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]) if all(type(entry[key]) is int for key in NUMBERS) else None
            )
            out += [f"{where}.{problem}" for problem in navigation.problems(entry["navigation"], outer)]
        if "header" in entry:
            if entry["role"] != "header":
                out.append(f"{where}.header belongs only to a header slot")
            outer = (
                [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]] if all(type(entry[key]) is int for key in NUMBERS) else None
            )
            out += [f"{where}.{problem}" for problem in headers.definition_problems(entry["header"], outer)]
        if "slicer" in entry:
            chosen = entry["slicer"]
            if entry["role"] != "slicer":
                out.append(f"{where}.slicer belongs only to a slicer slot")
            if not isinstance(chosen, dict):
                out.append(config.data(*MESSAGES_PATH)["slots"]["slicer_mapping"].format(where=where, keys=config.listed(SLICER_KEYS)))
            else:
                out += [
                    config.data(*MESSAGES_PATH)["slots"]["slicer_setting"].format(where=where, key=key, keys=config.listed(SLICER_KEYS))
                    for key in chosen
                    if key not in SLICER_KEYS
                ]
                if "mode" in chosen and (not isinstance(chosen["mode"], str) or not chosen["mode"]):
                    out.append(f"{where}.slicer.mode must name a slicer mode")
                if "field_type" in chosen and chosen["field_type"] not in ("date", "number", "text"):
                    out.append(f"{where}.slicer.field_type must be date, number or text")
                out += [f"{where}.slicer.{key} must be a mapping" for key in ("objects", "container") if key in chosen and not isinstance(chosen[key], dict)]
                if "label" in chosen:
                    label = chosen["label"]
                    boxes = isinstance(label, dict) and all(
                        isinstance(label.get(key), list) and len(label[key]) == 4 and all(type(v) is int for v in label[key]) for key in ("box", "input")
                    )
                    if not boxes or set(label) != set(SLICER_LABEL_KEYS) or not isinstance(label["style"], dict):
                        out.append(config.data(*MESSAGES_PATH)["slots"]["slicer_label"].format(where=where, keys=config.listed(SLICER_LABEL_KEYS)))
        if "visual" in entry:
            chosen = entry["visual"]
            if entry["role"] != "visual":
                out.append(f"{where}.visual belongs only to a visual slot")
            if not isinstance(chosen, dict):
                out.append(config.data(*MESSAGES_PATH)["slots"]["visual_mapping"].format(where=where, keys=config.listed(VISUAL_KEYS)))
            else:
                out += [
                    config.data(*MESSAGES_PATH)["slots"]["visual_setting"].format(where=where, key=key, keys=config.listed(VISUAL_KEYS))
                    for key in chosen
                    if key not in VISUAL_KEYS
                ]
                if chosen.get("kind") not in ("chart", "grid", "plain"):
                    out.append(f"{where}.visual.kind must be chart, grid or plain")
                if "visual" in chosen and (not isinstance(chosen["visual"], str) or not chosen["visual"]):
                    out.append(f"{where}.visual.visual must name a catalog visual kind")
                if "preview_component" in chosen and (not isinstance(chosen["preview_component"], str) or not chosen["preview_component"].strip()):
                    out.append(f"{where}.visual.preview_component must name a fixed preview component")
                if "legend_binding" in chosen and chosen["legend_binding"] not in LEGEND_BINDINGS:
                    out.append(config.data(*MESSAGES_PATH)["slots"]["legend_binding"].format(where=where, bindings=config.listed(LEGEND_BINDINGS)))
                if "unrepresented" in chosen:
                    out += appearance_gaps(chosen["unrepresented"], where)
                if "palette" in chosen and (not isinstance(chosen["palette"], list) or any(not isinstance(color, str) for color in chosen["palette"])):
                    out.append(f"{where}.visual.palette must be an ordered list of colours")
                out += [f"{where}.visual.{key} must be a mapping" for key in ("objects", "container") if key in chosen and not isinstance(chosen[key], dict)]
                out += [f"{where}.visual.{key} must be true or false" for key in ("gradient", "heatmap") if key in chosen and type(chosen[key]) is not bool]
                if "databars" in chosen:
                    out += _databar_problems(chosen["databars"], f"{where}.visual.databars")
        if "figure" in entry:
            chosen = entry["figure"]
            if entry["role"] != "figure":
                out.append(f"{where}.figure belongs only to a figure slot")
            if not isinstance(chosen, dict):
                out.append(config.data(*MESSAGES_PATH)["slots"]["figure_mapping"].format(where=where, keys=config.listed(FIGURE_KEYS)))
            else:
                out += [
                    config.data(*MESSAGES_PATH)["slots"]["figure_setting"].format(where=where, key=key, keys=config.listed(FIGURE_KEYS))
                    for key in chosen
                    if key not in (*FIGURE_KEYS, "components", "value_box", "label_box")
                ]
                outer = (
                    [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]]
                    if all(type(entry[key]) is int for key in NUMBERS)
                    else None
                )
                out += [f"{where}.{problem}" for problem in figure_components.problems(chosen, outer)]
                out += [f"{where}.figure.{key} must be a mapping" for key in FIGURE_KEYS if key in chosen and not isinstance(chosen[key], dict)]
        if "control" in entry:
            if entry["role"] != "control":
                out.append(f"{where}.control belongs only to a control slot")
            outer = (
                [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]] if all(type(entry[key]) is int for key in NUMBERS) else None
            )
            out += [f"{where}.{problem}" for problem in controls.definition_problems(entry["control"], outer)]
        if any(isinstance(entry[key], bool) or not isinstance(entry[key], int) for key in NUMBERS):
            out.append(config.data(*MESSAGES_PATH)["slots"]["numbers"].format(where=where, keys=config.listed(NUMBERS)))
            continue
        if entry["width"] <= 0 or entry["height"] <= 0:
            out.append(f"{where}: width and height must be above zero")
        if entry["x"] < margin or entry["x"] + entry["width"] > right or entry["y"] < 0 or entry["y"] + entry["height"] > bottom:
            out.append(f"{where} must lie within the canvas and its side margins ({margin} to {right} across, 0 to {bottom} down)")
    return out


def appearance_gaps(value: object, where: str) -> list[str]:
    if not isinstance(value, list):
        return [f"{where}.unrepresented must be a list of feature descriptions and evidence boxes"]
    for item in value:
        if not isinstance(item, dict) or set(item) != {"feature", "box"} or not isinstance(item["feature"], str) or not item["feature"].strip():
            return [f"{where}.unrepresented entries need a feature description and a box"]
        box = item["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box) or box[0] >= box[2] or box[1] >= box[3]:
            return [f"{where}.unrepresented entries need a nonempty canvas evidence box"]
    return []


def supports_legend(binding: str, roles: dict, palette: dict) -> bool:
    series = palette.get("series_roles", ("Series",))
    if binding == "measures":
        return sum(len(roles.get(key, [])) for key in palette.get("measures", ("Y", "Y2"))) > 1
    keys = series if binding == "series" else [key for key in palette.get("groups", ("Category",)) if key not in series]
    return any(roles.get(key) for key in keys)


def _databar_problems(value: object, where: str) -> list[str]:
    if not isinstance(value, list):
        return [f"{where} must be a list of scoped column data bars"]
    out, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != set(DATABAR_KEYS):
            out.append(config.data(*MESSAGES_PATH)["slots"]["databars"].format(where=where, keys=config.listed(DATABAR_KEYS)))
            continue
        index = entry["index"]
        if type(index) is not int or index < 0 or index in seen:
            out.append(f"{where}.index must be a unique whole column index zero or above")
        else:
            seen.add(index)
        if entry["type"] != "number":
            out.append(f"{where}.type must be number for a data-bar column")
        for key in ("hide_text", "reverse"):
            if type(entry[key]) is not bool:
                out.append(f"{where}.{key} must be true or false")
    return out


def room(box: Region, bounds: Region, others: list[Region], shared: set[Region] | None = None) -> Region:
    shared = shared or set()
    beside = [other for other in others if other[1] < box[3] and box[1] < other[3]]
    left = max([bounds[0], *((other[2] + box[0]) // 2 if other in shared else other[2] for other in beside if other[2] <= box[0])])
    right = min([bounds[2], *((box[2] + other[0]) // 2 if other in shared else other[0] for other in beside if other[0] >= box[2])])
    across = [other for other in others if other[0] < right and left < other[2]]
    top = max([bounds[1], *((other[3] + box[1]) // 2 if other in shared else other[3] for other in across if other[3] <= box[1])])
    bottom = min([bounds[3], *((box[3] + other[1]) // 2 if other in shared else other[1] for other in across if other[1] >= box[3])])
    return left, top, right, bottom


def reading_order(regions: list[Region]) -> list[Region]:
    rows: list[list[Region]] = []
    for region in sorted(regions, key=lambda box: (box[1], box[0])):
        if rows and 2 * region[1] < rows[-1][0][1] + rows[-1][0][3]:
            rows[-1].append(region)
        else:
            rows.append([region])
    return [region for row in rows for region in sorted(row)]


def arranged(size: tuple[int, int], regions: dict[str, list[Region]]) -> dict:
    width, height = size
    ordered = [(role, region) for role in ROLES for region in reading_order(regions.get(role, []))]
    margin = max(min((min(left, width - right) for _, (left, _, right, _) in ordered), default=0), 0)
    found = []
    for role, (left, top, right, bottom) in ordered:
        left, top, right, bottom = max(left, 0), max(top, 0), min(right, width), min(bottom, height)
        if left < right and top < bottom:
            found.append({"role": role, "x": left, "y": top, "width": right - left, "height": bottom - top})
    return {"canvas": {"width": width, "height": height, "margin": margin}, "slots": found}


def _fixed(slot: Slot) -> bool:
    return bool(slot.slicer.get("label") or any(key in slot.figure for key in ("components", "value_box", "label_box")))


def _shares(sizes: list[int], start: int, end: int, gap: int) -> list[tuple[int, int]]:
    room = end - start - gap * (len(sizes) - 1)
    out, at, left = [], start, sum(sizes)
    for size in sizes:
        taken = room * size // left if left else 0
        out.append((at, taken))
        at, room, left = at + taken + gap, room - taken, left - size
    return out


def _gap(spans: list[tuple[int, int]]) -> int:
    ordered = sorted(spans)
    found = [later[0] - earlier[1] for earlier, later in zip(ordered, ordered[1:], strict=False) if later[0] > earlier[1]]
    return min(found, default=0)


def spread(held: list[Slot], count: int, found: list[Slot], tall: bool) -> list[Box]:
    boxes = [slot.box for slot in held]
    if not 0 < count < len(held) or any(_fixed(slot) for slot in held[:count]):
        return boxes[:count]
    rows: list[list[int]] = []
    for index in sorted(range(len(boxes)), key=lambda i: (boxes[i].y, boxes[i].x)):
        if rows and 2 * boxes[index].y < boxes[rows[-1][0]].y + boxes[rows[-1][0]].bottom:
            rows[-1].append(index)
        else:
            rows.append([index])
    used = [row for row in rows if any(index < count for index in row)]
    tops = [min(boxes[i].y for i in row) for row in rows]
    bottoms = [max(boxes[i].bottom for i in row) for row in rows]
    heights = [bottoms[rows.index(row)] - tops[rows.index(row)] for row in used]
    lines = (
        _shares(heights, min(tops), max(bottoms), _gap(list(zip(tops, bottoms, strict=True))))
        if tall and len(used) < len(rows)
        else [(tops[rows.index(row)], height) for row, height in zip(used, heights, strict=True)]
    )
    out = dict(enumerate(boxes))
    for row, (top, height) in zip(used, lines, strict=True):
        kept = sorted((i for i in row if i < count), key=lambda i: boxes[i].x)
        spans = [(boxes[i].x, boxes[i].right) for i in row]
        across = (
            _shares([boxes[i].width for i in kept], min(a for a, _ in spans), max(b for _, b in spans), _gap(spans))
            if len(kept) < len(row)
            else [(boxes[i].x, boxes[i].width) for i in kept]
        )
        for index, (x, width) in zip(kept, across, strict=True):
            out[index] = Box(x, top, width, height)
    grown = [out[index] for index in range(count)]
    others = [slot.box for slot in found if slot.role != held[0].role]
    for before, after in zip(boxes, grown, strict=False):
        for other in others:
            if _overlap(after, other) and not _overlap(before, other):
                return boxes[:count]
    return grown


def _overlap(first: Box, second: Box) -> bool:
    return first.x < second.right and second.x < first.right and first.y < second.bottom and second.y < first.bottom
