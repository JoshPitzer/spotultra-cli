from math import ceil
from statistics import median

from .... import config
from ....core.design import shades
from ....exchange import layout

EXAMPLE_DIR = "example"
COMPARISON_FILE = "comparison.yaml"
RECORDS_FILE = "records.yaml"
TARGETS_FILE = "targets.yaml"


def _guide() -> dict:
    return config.data(EXAMPLE_DIR, COMPARISON_FILE)


def _records() -> dict:
    return config.data(EXAMPLE_DIR, RECORDS_FILE)


def _keys() -> dict:
    return layout.names()["template_comparison"]


def _named_roles() -> tuple:
    return tuple(name for target in config.data(EXAMPLE_DIR, TARGETS_FILE).values() for name in target.get("names", []))


def map_box(box, size, frame):
    left, top, right, bottom = frame
    return (
        round(left + box[0] * (right - left) / size[0]),
        round(top + box[1] * (bottom - top) / size[1]),
        round(left + box[2] * (right - left) / size[0]),
        round(top + box[3] * (bottom - top) / size[1]),
    )


def _color(samples):
    return tuple(round(median(channel)) for channel in zip(*samples, strict=True))


def _corner_inset(image, bounds, radius, dx, dy, limits):
    corners = _guide()["corners"]
    left, top, right, bottom = bounds
    x = left if dx == 1 else right - 1
    y = top if dy == 1 else bottom - 1
    reach = max(corners["min_reach"], ceil(radius / 2))
    arm = ceil(radius) + 1

    def pixel(i, j):
        return image.getpixel((x + dx * i, y + dy * j))[:3]

    exterior_x = min(reach, x - limits[0] if dx == 1 else limits[2] - 1 - x)
    exterior_y = min(reach, y - limits[1] if dy == 1 else limits[3] - 1 - y)
    if min(exterior_x, exterior_y) < 1:
        return None
    if arm + corners["margin"] >= min(right - left, bottom - top) // 2:
        return None

    def boundary(horizontal):
        def at(i):
            return _color([pixel(i, j) if horizontal else pixel(j, i) for j in range(arm, arm + corners["band"])])

        start = -exterior_x if horizontal else -exterior_y
        outside, inside = at(start), at(reach)
        if shades.colour_distance(outside, inside) < corners["contrast"]:
            return None
        for offset in range(start + 1, reach):
            if shades.colour_distance(at(offset), inside) < shades.colour_distance(at(offset), outside):
                return offset, outside, inside
        return None

    bx, by = boundary(True), boundary(False)
    if bx is None or by is None:
        return None
    ix, outside_x, inside_x = bx
    iy, outside_y, inside_y = by
    if shades.colour_distance(inside_x, inside_y) >= min(shades.colour_distance(inside_x, outside_x), shades.colour_distance(inside_y, outside_y)):
        return None
    inside = _color((inside_x, inside_y))
    for step in range(arm):
        shade = pixel(ix + step, iy + step)
        if shades.colour_distance(shade, inside) < min(shades.colour_distance(shade, outside_x), shades.colour_distance(shade, outside_y)):
            return step
    return None


def _corners(component, source, screenshot, frame, radius):
    guide, comparison, names = _guide(), _keys(), _records()["corner_names"]
    limits, texts = guide["corners"], guide["observations"]
    keys, observed, statuses = comparison["component"], comparison["observation"], comparison["statuses"]
    status, measurements, source_inset, rendered_inset = observed["status"], observed["measurements"], observed["source_inset"], observed["rendered_inset"]
    box, captured = component[keys["box"]], component[keys["source_box"]]
    screen_box = map_box(box, source.size, frame)
    scale = min((frame[2] - frame[0]) / source.width, (frame[3] - frame[1]) / source.height)
    result = {observed["recorded_radius_px"]: radius, observed["units"]: texts["corner_units"], measurements: {}}
    if radius * min(1, scale) < limits["min_radius"]:
        return {**result, status: statuses["unavailable"], observed["reason"]: texts["curve_too_small"]}
    for name, dx, dy in ((names["top_left"], 1, 1), (names["top_right"], -1, 1), (names["bottom_left"], 1, -1), (names["bottom_right"], -1, -1)):
        original = _corner_inset(source, captured, radius, dx, dy, (0, 0, *source.size))
        rendered = _corner_inset(screenshot, screen_box, radius * scale, dx, dy, frame)
        if original is not None and rendered is not None:
            result[measurements][name] = {source_inset: original, rendered_inset: round(rendered / scale, 1)}
    readings = list(result[measurements].values())
    tolerance = max(1, 1 / scale)
    curved = [reading for reading in readings if reading[source_inset] > tolerance]
    if len(curved) < limits["min_curved"]:
        return {**result, status: statuses["unavailable"], observed["reason"]: texts["too_few_corners"]}
    if all(reading[rendered_inset] <= tolerance for reading in curved):
        return {
            **result,
            status: statuses["different"],
            observed["finding"]: texts["corners_square"],
        }
    return {**result, status: statuses["measured"], observed["finding"]: texts["corners_measured"]}


def _edge_mark(image, box):
    limits = _guide()["text_fit"]
    left, top, right, bottom = box
    height = bottom - top
    if height < limits["min_height"] or right - left < height:
        return None
    strip = min(ceil(height / 2), right - left)
    y0, y1 = top + height // limits["inset_divisor"], bottom - height // limits["inset_divisor"]
    columns = []
    for x in range(right - strip, right):
        samples = [image.getpixel((x, y))[:3] for y in range(y0, y1)]
        colour = _color(samples)
        columns.append(colour if max(shades.colour_distance(v, colour) for v in samples) <= limits["tolerance"] else None)
    for start in range(1, len(columns)):
        colour, previous = columns[start], columns[start - 1]
        if colour is None or previous is None or shades.colour_distance(colour, previous) < limits["contrast"]:
            continue
        end = start + 1
        while end < len(columns) and columns[end] is not None and shades.colour_distance(columns[end], colour) <= limits["tolerance"]:
            end += 1
        if end - start <= ceil(height / limits["mark_divisor"]) and (
            end == len(columns) or (columns[end] is not None and shades.colour_distance(columns[end], previous) <= limits["tolerance"])
        ):
            mark = _keys()["mark"]
            return {mark["box"]: [right - strip + start, y0, right - strip + end, y1], mark["colour"]: shades.hex_colour(colour)}
    return None


def inspect(component, source_canvas, screenshot, frame):
    comparison = _keys()
    keys, observed, statuses = comparison["component"], comparison["observation"], comparison["statuses"]
    boxes = (component.get(keys["box"]), component.get(keys["source_box"]))
    if any(not b or not (0 <= b[0] < b[2] <= source_canvas.width and 0 <= b[1] < b[3] <= source_canvas.height) for b in boxes):
        return {}
    role = component[keys["role"]]
    design = component.get(keys["design"]) or {}
    records = _records()
    roles, choice = records["designs"], records["design_choice"]
    if role in (roles["figure"], roles["slicer"], roles["visual"]) and isinstance(design, dict):
        radius = design.get(choice["radius"], (design.get(choice["surface"]) or {}).get(choice["radius"]))
        if type(radius) is int and radius > 0:
            return {observed["corners"]: _corners(component, source_canvas, screenshot, frame, radius)}
    if role in _named_roles():
        source_mark = _edge_mark(source_canvas, component[keys["box"]])
        rendered_mark = _edge_mark(screenshot, map_box(component[keys["box"]], source_canvas.size, frame))
        evidence = {observed["source_mark"]: source_mark, observed["rendered_mark"]: rendered_mark, observed["status"]: statuses["measured"]}
        if rendered_mark and not source_mark:
            evidence.update({observed["status"]: statuses["inspect"], observed["finding"]: _guide()["observations"]["edge_mark"]})
        return {observed["text_fit"]: evidence}
    return {}
