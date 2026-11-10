from dataclasses import dataclass

from .layout import Box

ROLES = ("header", "navigation", "slicer", "figure", "visual", "control")
PANELS = ("figure", "visual")
PAGE_KEYS = {"slicer": "slicers", "figure": "figures", "visual": "visuals"}
UNPLACED = ("headline", "strip", "views", "open")
KEYS = ("role", "x", "y", "width", "height")
NUMBERS = KEYS[1:]
Region = tuple[int, int, int, int]


@dataclass(frozen=True)
class Slot:
    role: str
    box: Box


def read(entries: object) -> list[Slot]:
    return [Slot(str(e["role"]), Box(int(e["x"]), int(e["y"]), int(e["width"]), int(e["height"]))) for e in entries or []]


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
        if not isinstance(entry, dict) or sorted(entry) != sorted(KEYS):
            out.append(f"{where} must hold exactly {', '.join(KEYS)}")
            continue
        if entry["role"] not in ROLES:
            out.append(f"{where}: `{entry['role']}` is not a role the writer fills ({', '.join(ROLES)})")
        if any(isinstance(entry[key], bool) or not isinstance(entry[key], int) for key in NUMBERS):
            out.append(f"{where}: {', '.join(NUMBERS)} must be whole numbers")
            continue
        if entry["width"] <= 0 or entry["height"] <= 0:
            out.append(f"{where}: width and height must be above zero")
        if entry["x"] < margin or entry["x"] + entry["width"] > right or entry["y"] < 0 or entry["y"] + entry["height"] > bottom:
            out.append(f"{where} must lie within the canvas and its side margins ({margin} to {right} across, 0 to {bottom} down)")
    return out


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
