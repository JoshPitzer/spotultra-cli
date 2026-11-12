from math import ceil
from statistics import median

from ....core.design import shades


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
    left, top, right, bottom = bounds
    x = left if dx == 1 else right - 1
    y = top if dy == 1 else bottom - 1
    reach = max(2, ceil(radius / 2))
    arm = ceil(radius) + 1

    def pixel(i, j):
        return image.getpixel((x + dx * i, y + dy * j))[:3]

    exterior_x = min(reach, x - limits[0] if dx == 1 else limits[2] - 1 - x)
    exterior_y = min(reach, y - limits[1] if dy == 1 else limits[3] - 1 - y)
    if min(exterior_x, exterior_y) < 1:
        return None
    if arm + 2 >= min(right - left, bottom - top) // 2:
        return None

    def boundary(horizontal):
        def at(i):
            return _color([pixel(i, j) if horizontal else pixel(j, i) for j in range(arm, arm + 3)])

        start = -exterior_x if horizontal else -exterior_y
        outside, inside = at(start), at(reach)
        if shades.colour_distance(outside, inside) < 4:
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
    box, captured = component["box"], component["source_box"]
    screen_box = map_box(box, source.size, frame)
    scale = min((frame[2] - frame[0]) / source.width, (frame[3] - frame[1]) / source.height)
    result = {"recorded_radius_px": radius, "units": "report pixels measured diagonally inward from the panel edges", "measurements": {}}
    if radius * min(1, scale) < 4:
        return {**result, "status": "unavailable", "reason": "The recorded curve is too small to resolve in both images at this scale."}
    for name, dx, dy in (("top_left", 1, 1), ("top_right", -1, 1), ("bottom_left", 1, -1), ("bottom_right", -1, -1)):
        original = _corner_inset(source, captured, radius, dx, dy, (0, 0, *source.size))
        rendered = _corner_inset(screenshot, screen_box, radius * scale, dx, dy, frame)
        if original is not None and rendered is not None:
            result["measurements"][name] = {"source_inset": original, "rendered_inset": round(rendered / scale, 1)}
    readings = list(result["measurements"].values())
    tolerance = max(1, 1 / scale)
    curved = [reading for reading in readings if reading["source_inset"] > tolerance]
    if len(curved) < 2:
        return {**result, "status": "unavailable", "reason": "Fewer than two corners show a measurable source curve against the surrounding surface."}
    if all(reading["rendered_inset"] <= tolerance for reading in curved):
        return {
            **result,
            "status": "different",
            "finding": "The source corners cut inward but the same rendered corners appear square. Inspect the native surface.",
        }
    return {**result, "status": "measured", "finding": "Compare the measured corner insets with the corresponding crops."}


def _edge_mark(image, box):
    left, top, right, bottom = box
    height = bottom - top
    if height < 4 or right - left < height:
        return None
    strip = min(ceil(height / 2), right - left)
    y0, y1 = top + height // 4, bottom - height // 4
    columns = []
    for x in range(right - strip, right):
        samples = [image.getpixel((x, y))[:3] for y in range(y0, y1)]
        colour = _color(samples)
        columns.append(colour if max(shades.colour_distance(v, colour) for v in samples) <= 4 else None)
    for start in range(1, len(columns)):
        colour, previous = columns[start], columns[start - 1]
        if colour is None or previous is None or shades.colour_distance(colour, previous) < 12:
            continue
        end = start + 1
        while end < len(columns) and columns[end] is not None and shades.colour_distance(columns[end], colour) <= 4:
            end += 1
        if end - start <= ceil(height / 3) and (end == len(columns) or (columns[end] is not None and shades.colour_distance(columns[end], previous) <= 4)):
            return {"box": [right - strip + start, y0, right - strip + end, y1], "colour": shades.hex_colour(colour)}
    return None


def inspect(component, source_canvas, screenshot, frame):
    boxes = (component.get("box"), component.get("source_box"))
    if any(not b or not (0 <= b[0] < b[2] <= source_canvas.width and 0 <= b[1] < b[3] <= source_canvas.height) for b in boxes):
        return {}
    role = component["role"]
    design = component.get("design") or {}
    if role in ("figure", "slicer", "visual") and isinstance(design, dict):
        radius = design.get("radius", (design.get("surface") or {}).get("radius"))
        if type(radius) is int and radius > 0:
            return {"corners": _corners(component, source_canvas, screenshot, frame, radius)}
    if role in ("title", "subtitle"):
        source_mark = _edge_mark(source_canvas, component["box"])
        rendered_mark = _edge_mark(screenshot, map_box(component["box"], source_canvas.size, frame))
        evidence = {"source_mark": source_mark, "rendered_mark": rendered_mark, "status": "measured"}
        if rendered_mark and not source_mark:
            evidence.update(
                status="inspect", finding="A vertical mark appears at the rendered textbox edge. Check the text room and verify overflow in the viewer."
            )
        return {"text_fit": evidence}
    return {}
