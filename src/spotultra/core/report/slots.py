from dataclasses import dataclass, field
from itertools import pairwise

from ... import config, datafiles
from . import controls, figure_components, headers, navigation
from .layout import Box


def _values() -> dict:
    return config.data(*datafiles.REPORT_SLOTS)


def _spec() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["slots"]


ROLES = tuple(_values()["roles"].values())
PANELS = tuple(_values()["roles"][name] for name in _values()["panels"])
PAGE_KEYS = {_values()["roles"][role]: _spec()[key] for role, key in _values()["page_keys"].items()}
UNPLACED = tuple(_spec()[name] for name in _spec()["unplaced"])
KEYS = tuple(_values()["keys"])
NUMBERS = KEYS[1:]
SLICER_KEYS = tuple(_values()["slicer_keys"])
SLICER_LABEL_KEYS = tuple(_values()["slicer_label_keys"])
FIGURE_KEYS = tuple(_values()["figure_keys"])
VISUAL_KEYS = tuple(_values()["visual_keys"])
LEGEND_BINDINGS = tuple(_values()["legend_bindings"].values())
DATABAR_KEYS = tuple(_values()["databar_keys"])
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
    properties = config.data(*datafiles.FORMATS_PBIR)["properties"]
    top, bottom = properties["top"], properties["bottom"]
    outer = slot.box
    upper = [other for other in inside if 2 * other.box.y + other.box.height < 2 * outer.y + outer.height]
    lower = [other for other in inside if other not in upper]
    held = {
        top: max((other.box.bottom + other.box.y - 2 * outer.y for other in upper), default=0),
        bottom: max((2 * outer.bottom - other.box.y - other.box.bottom for other in lower), default=0),
    }
    spans = {top: upper, bottom: lower}
    wide = {side for side, row in spans.items() if row and 2 * (max(other.box.right for other in row) - min(other.box.x for other in row)) >= outer.width}
    return {side: depth for side, depth in held.items() if side in wide and 0 < depth < outer.height}


def problems(entries: object, canvas: dict) -> list[str]:
    if entries is None:
        return []
    texts = _texts()
    if not isinstance(entries, list) or not entries:
        return [texts["list"].format(keys=config.listed(NUMBERS))]
    values, member = _values(), config.data(*datafiles.MESSAGES_CORE_REPORT)["headers"]["problem"]
    roles = values["roles"]
    out: list[str] = []
    margin, right, bottom = int(canvas["margin"]), int(canvas["width"]) - int(canvas["margin"]), int(canvas["height"])
    for index, entry in enumerate(entries):
        where = texts["slot"].format(index=index)
        if not isinstance(entry, dict) or not set(KEYS) <= set(entry) or set(entry) - {*KEYS, "slicer", "figure", "control", "visual", "header", "navigation"}:
            out.append(texts["keys"].format(where=where, keys=config.listed(KEYS)))
            continue
        _role_problems(entry, where, texts, roles, member, out)
        _slicer_problems(entry, where, texts, values, roles, out)
        _visual_problems(entry, where, texts, values, roles, out)
        _figure_control_problems(entry, where, texts, roles, member, out)
        if any(isinstance(entry[key], bool) or not isinstance(entry[key], int) for key in NUMBERS):
            out.append(texts["numbers"].format(where=where, keys=config.listed(NUMBERS)))
            continue
        if entry["width"] <= 0 or entry["height"] <= 0:
            out.append(texts["size"].format(where=where))
        if entry["x"] < margin or entry["x"] + entry["width"] > right or entry["y"] < 0 or entry["y"] + entry["height"] > bottom:
            out.append(texts["canvas"].format(where=where, margin=margin, right=right, bottom=bottom))
    return out


def _role_problems(entry: dict, where: str, texts: dict, roles: dict, member: str, out: list[str]) -> None:
    if entry["role"] not in ROLES:
        out.append(texts["role"].format(where=where, role=entry["role"], roles=config.listed(ROLES)))
    if entry["role"] == roles["control"] and "control" not in entry:
        out.append(texts["control_required"].format(where=where))
    if entry["role"] == roles["header"] and "header" not in entry:
        out.append(texts["header_required"].format(where=where))
    if "navigation" in entry:
        if entry["role"] != roles["navigation"]:
            out.append(texts["navigation_only"].format(where=where))
        outer = (entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]) if all(type(entry[key]) is int for key in NUMBERS) else None
        out += [member.format(where=where, problem=problem) for problem in navigation.problems(entry["navigation"], outer)]
    if "header" in entry:
        if entry["role"] != roles["header"]:
            out.append(texts["header_only"].format(where=where))
        outer = [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]] if all(type(entry[key]) is int for key in NUMBERS) else None
        out += [member.format(where=where, problem=problem) for problem in headers.definition_problems(entry["header"], outer)]


def _slicer_problems(entry: dict, where: str, texts: dict, values: dict, roles: dict, out: list[str]) -> None:
    if "slicer" in entry:
        chosen = entry["slicer"]
        if entry["role"] != roles["slicer"]:
            out.append(texts["slicer_only"].format(where=where))
        if not isinstance(chosen, dict):
            out.append(texts["slicer_mapping"].format(where=where, keys=config.listed(SLICER_KEYS)))
        else:
            out += [texts["slicer_setting"].format(where=where, key=key, keys=config.listed(SLICER_KEYS)) for key in chosen if key not in SLICER_KEYS]
            if "mode" in chosen and (not isinstance(chosen["mode"], str) or not chosen["mode"]):
                out.append(texts["slicer_mode"].format(where=where))
            if "field_type" in chosen and chosen["field_type"] not in values["field_types"].values():
                out.append(texts["field_type"].format(where=where))
            out += [texts["slicer_key"].format(where=where, key=key) for key in ("objects", "container") if key in chosen and not isinstance(chosen[key], dict)]
            if "label" in chosen:
                label = chosen["label"]
                boxes = isinstance(label, dict) and all(
                    isinstance(label.get(key), list) and len(label[key]) == 4 and all(type(v) is int for v in label[key]) for key in ("box", "input")
                )
                if not boxes or set(label) != set(SLICER_LABEL_KEYS) or not isinstance(label["style"], dict):
                    out.append(texts["slicer_label"].format(where=where, keys=config.listed(SLICER_LABEL_KEYS)))


def _visual_problems(entry: dict, where: str, texts: dict, values: dict, roles: dict, out: list[str]) -> None:
    if "visual" in entry:
        chosen = entry["visual"]
        if entry["role"] != roles["visual"]:
            out.append(texts["visual_only"].format(where=where))
        if not isinstance(chosen, dict):
            out.append(texts["visual_mapping"].format(where=where, keys=config.listed(VISUAL_KEYS)))
        else:
            out += [texts["visual_setting"].format(where=where, key=key, keys=config.listed(VISUAL_KEYS)) for key in chosen if key not in VISUAL_KEYS]
            if chosen.get("kind") not in values["visual_kinds"].values():
                out.append(texts["visual_kind"].format(where=where))
            if "visual" in chosen and (not isinstance(chosen["visual"], str) or not chosen["visual"]):
                out.append(texts["visual_visual"].format(where=where))
            if "preview_component" in chosen and (not isinstance(chosen["preview_component"], str) or not chosen["preview_component"].strip()):
                out.append(texts["preview_component"].format(where=where))
            if "legend_binding" in chosen and chosen["legend_binding"] not in LEGEND_BINDINGS:
                out.append(texts["legend_binding"].format(where=where, bindings=config.listed(LEGEND_BINDINGS)))
            if "unrepresented" in chosen:
                out += appearance_gaps(chosen["unrepresented"], where)
            if "palette" in chosen and (not isinstance(chosen["palette"], list) or any(not isinstance(color, str) for color in chosen["palette"])):
                out.append(texts["palette"].format(where=where))
            out += [texts["visual_key"].format(where=where, key=key) for key in ("objects", "container") if key in chosen and not isinstance(chosen[key], dict)]
            out += [texts["visual_flag"].format(where=where, key=key) for key in ("gradient", "heatmap") if key in chosen and type(chosen[key]) is not bool]
            if "databars" in chosen:
                out += _databar_problems(chosen["databars"], texts["databars_where"].format(where=where))


def _figure_control_problems(entry: dict, where: str, texts: dict, roles: dict, member: str, out: list[str]) -> None:
    if "figure" in entry:
        chosen = entry["figure"]
        if entry["role"] != roles["figure"]:
            out.append(texts["figure_only"].format(where=where))
        if not isinstance(chosen, dict):
            out.append(texts["figure_mapping"].format(where=where, keys=config.listed(FIGURE_KEYS)))
        else:
            out += [
                texts["figure_setting"].format(where=where, key=key, keys=config.listed(FIGURE_KEYS))
                for key in chosen
                if key not in (*FIGURE_KEYS, "components", "value_box", "label_box")
            ]
            outer = (
                [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]] if all(type(entry[key]) is int for key in NUMBERS) else None
            )
            out += [member.format(where=where, problem=problem) for problem in figure_components.problems(chosen, outer)]
            out += [texts["figure_key"].format(where=where, key=key) for key in FIGURE_KEYS if key in chosen and not isinstance(chosen[key], dict)]
    if "control" in entry:
        if entry["role"] != roles["control"]:
            out.append(texts["control_only"].format(where=where))
        outer = [entry["x"], entry["y"], entry["x"] + entry["width"], entry["y"] + entry["height"]] if all(type(entry[key]) is int for key in NUMBERS) else None
        out += [member.format(where=where, problem=problem) for problem in controls.definition_problems(entry["control"], outer)]


def appearance_gaps(value: object, where: str) -> list[str]:
    texts = _texts()
    if not isinstance(value, list):
        return [texts["unrepresented"].format(where=where)]
    for item in value:
        if not isinstance(item, dict) or set(item) != {"feature", "box"} or not isinstance(item["feature"], str) or not item["feature"].strip():
            return [texts["unrepresented_entry"].format(where=where)]
        box = item["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(n) is not int for n in box) or box[0] >= box[2] or box[1] >= box[3]:
            return [texts["unrepresented_box"].format(where=where)]
    return []


def supports_legend(binding: str, roles: dict, palette: dict) -> bool:
    names, bindings = config.data(*datafiles.FORMATS_PBIR)["visual_roles"], _values()["legend_bindings"]
    series = palette.get("series_roles", (names["series"],))
    if binding == bindings["measures"]:
        return sum(len(roles.get(key, [])) for key in palette.get("measures", (names["y"], names["y2"]))) > 1
    keys = series if binding == bindings["series"] else [key for key in palette.get("groups", (names["category"],)) if key not in series]
    return any(roles.get(key) for key in keys)


def _databar_problems(value: object, where: str) -> list[str]:
    texts = _texts()
    if not isinstance(value, list):
        return [texts["databars_list"].format(where=where)]
    out, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != set(DATABAR_KEYS):
            out.append(texts["databars"].format(where=where, keys=config.listed(DATABAR_KEYS)))
            continue
        index = entry["index"]
        if type(index) is not int or index < 0 or index in seen:
            out.append(texts["databar_index"].format(where=where))
        else:
            seen.add(index)
        if entry["type"] != _values()["databar_type"]:
            out.append(texts["databar_type"].format(where=where))
        for key in ("hide_text", "reverse"):
            if type(entry[key]) is not bool:
                out.append(texts["databar_flag"].format(where=where, key=key))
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
    found = [later[0] - earlier[1] for earlier, later in pairwise(ordered) if later[0] > earlier[1]]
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
