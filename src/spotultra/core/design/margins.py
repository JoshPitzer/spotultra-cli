import json
import math
import statistics
from itertools import pairwise

from PIL import Image, ImageChops, ImageDraw

from ...errors import ProjectError
from .constants import (
    ACROSS_SHARE,
    BAND_TOLERANCE,
    BORDER_TOLERANCE,
    CANVAS_MIN_SHARE,
    CENTRE,
    CORNER_MAX,
    GRID,
    MARGIN,
    QUANTUM,
    RUN_MIN,
    Box,
)
from .framing import _inset, corners, parse_box, validate_radius
from .geometry import _spans
from .shades import _far, _median, _share, canvas_colour, hex_colour, parse_colour


def parse_surface(text: str, size: tuple[int, int] | None = None) -> dict:
    try:
        surface = json.loads(text, object_pairs_hook=_surface_object)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"background surface must be a JSON object: {error}") from None
    return _surface_choice(surface, size)


def _surface_object(pairs: list[tuple]) -> dict:
    found = {}
    for key, value in pairs:
        if key in found:
            raise ProjectError(f"background surface repeats {key!r}")
        found[key] = value
    return found


def _surface_choice(surface: dict, size: tuple[int, int] | None) -> dict:
    if not isinstance(surface, dict) or set(surface) - {"box", "points", "radius", "colour", "gradient"}:
        raise ProjectError("background surface needs one box or points shape and one colour or gradient paint")
    if ("box" in surface) == ("points" in surface) or ("colour" in surface) == ("gradient" in surface):
        raise ProjectError("background surface needs exactly one box or points shape and exactly one colour or gradient paint")
    if "box" in surface:
        box = surface["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box):
            raise ProjectError("background surface box needs four whole pixel coordinates")
        bounds = parse_box(",".join(map(str, box)), size or (box[2], box[3]))
        radius = surface.get("radius", 0)
        radii = [radius] * 4 if type(radius) is int else radius
        if not isinstance(radii, list) or len(radii) != 4:
            raise ProjectError("background surface radius needs one whole number or four in top-left, top-right, bottom-right, bottom-left order")
        found = {"box": list(bounds), "radius": [validate_radius(value, (bounds[2] - bounds[0], bounds[3] - bounds[1])) for value in radii]}
    else:
        if "radius" in surface:
            raise ProjectError("background polygon points cannot have a radius")
        points = surface["points"]
        if not isinstance(points, list) or len(points) < 3:
            raise ProjectError("background polygon needs at least three distinct vertices")
        points = [_surface_point(point, size, integer=True) for point in points]
        _surface_polygon(points)
        found = {"points": points}
    if "colour" in surface:
        found["colour"] = hex_colour(parse_colour(surface["colour"]))
    else:
        gradient = surface["gradient"]
        if not isinstance(gradient, dict) or set(gradient) != {"from", "to", "stops"}:
            raise ProjectError("background gradient needs from, to and stops")
        first, last = (_surface_point(gradient[key], size, bounded=False) for key in ("from", "to"))
        distance = math.hypot(last[0] - first[0], last[1] - first[1])
        if not distance or not math.isfinite(distance):
            raise ProjectError("background gradient endpoints must define a finite nonzero direction")
        stops = gradient["stops"]
        if not isinstance(stops, list) or len(stops) < 2:
            raise ProjectError("background gradient needs at least two colour stops")
        normalized = []
        for stop in stops:
            if not isinstance(stop, list) or len(stop) != 2:
                raise ProjectError("background gradient stop must be [position, colour]")
            position = _surface_number(stop[0])
            if not 0 <= position <= 1 or (normalized and position <= normalized[-1][0]):
                raise ProjectError("background gradient stops must increase strictly between zero and one")
            normalized.append([position, hex_colour(parse_colour(stop[1]))])
        if normalized[0][0] != 0 or normalized[-1][0] != 1:
            raise ProjectError("background gradient stops must include zero and one endpoints")
        found["gradient"] = {"from": first, "to": last, "stops": normalized}
    return found


def _surface_number(value) -> float:
    if type(value) not in (int, float):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers")
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers") from None
    if not math.isfinite(number):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers")
    return number


def _surface_point(point, size: tuple[int, int] | None, integer: bool = False, bounded: bool = True) -> list:
    if not isinstance(point, list) or len(point) != 2 or (integer and any(type(value) is not int for value in point)):
        description = "two whole pixel coordinates" if integer else "two finite coordinates"
        raise ProjectError(f"background surface point needs {description}")
    values = point[:] if integer else [_surface_number(value) for value in point]
    if bounded and any(value < 0 or (size is not None and value > size[index]) for index, value in enumerate(values)):
        raise ProjectError("background surface points must lie within the canvas")
    return values


def _surface_polygon(points: list[list[int]]) -> None:
    if len({tuple(point) for point in points}) != len(points):
        raise ProjectError("background polygon vertices must be distinct; the closing edge is implicit")
    edges = list(pairwise([*points, points[0]]))
    if not sum(first[0] * last[1] - last[0] * first[1] for first, last in edges):
        raise ProjectError("background polygon must enclose nonzero area")

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, c):
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    for index, (a, b) in enumerate(edges):
        previous = points[index - 1]
        if turn(previous, a, b) == 0 and (a[0] - previous[0]) * (b[0] - a[0]) + (a[1] - previous[1]) * (b[1] - a[1]) < 0:
            raise ProjectError("background polygon edges cannot double back")
        for other, (c, d) in enumerate(edges[index + 1 :], index + 1):
            if other == index + 1 or (index == 0 and other == len(edges) - 1):
                continue
            abc, abd, cda, cdb = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
            crossing = abc * abd < 0 and cda * cdb < 0
            touching = any(
                value == 0 and on_segment(first, last, point) for value, first, last, point in ((abc, a, b, c), (abd, a, b, d), (cda, c, d, a), (cdb, c, d, b))
            )
            if crossing or touching:
                raise ProjectError("background polygon edges cannot cross or touch nonadjacent edges")


def background(
    canvas: Image.Image,
    corner_radii: dict[str, int] | None = None,
    frame_cleanup: dict | None = None,
    colour: str | None = None,
    surfaces: list[dict] | None = None,
) -> tuple[Image.Image, dict]:
    w, h = canvas.size
    px = canvas.load()
    radius = corners(canvas) if corner_radii is None else corner_radii
    matte = (frame_cleanup or {}).get("matte")
    chosen_surfaces = _background_choices(surfaces, canvas.size)
    if colour is not None:
        rgb = parse_colour(colour)
        finding = {"kind": "colour", "colour": hex_colour(rgb), "chosen_colour": hex_colour(rgb), "bands": [], "varies_across": False, "corners": radius}
        image, finding = _background_overlays(Image.new("RGB", canvas.size, rgb), finding, chosen_surfaces, canvas)
        return _matted(image, radius, matte), finding
    excludes = [tuple(box) for box in (frame_cleanup or {}).get("sample_excludes", [])]

    def excluded(x: int, y: int) -> bool:
        return any(left <= x < right and top <= y < bottom for left, top, right, bottom in excludes)

    def margins(y: int, start: int = 0, end: int = w) -> tuple[list, list]:
        left = min(end - 1, max(start, 2 + max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))))
        right = max(left + 1, min(end, w - 2 - max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))))
        if excludes:
            reach = min(end, max(left + MARGIN, CORNER_MAX + 2 * MARGIN))
            back = max(start - 1, min(right - MARGIN, w - CORNER_MAX - 2 * MARGIN) - 1)
            first = [px[x, y] for x in range(left, reach) if not excluded(x, y)][:MARGIN]
            last = [px[x, y] for x in range(right - 1, back, -1) if not excluded(x, y)][:MARGIN]
            return first, last
        return [px[x, y] for x in range(left, min(left + MARGIN, end))], [px[x, y] for x in range(max(start, right - MARGIN), right)]

    samples = [margins(y) for y in range(h)]
    native_samples = [tuple([px[x, y] for x in span if not excluded(x, y)] for span in (range(min(MARGIN, w)), range(max(0, w - MARGIN), w))) for y in range(h)]
    surfaces = _background_sides(canvas, native_samples, excluded)
    left = max((surface["box"][2] for surface in surfaces if surface["box"][0] == 0), default=0)
    right = min((surface["box"][0] for surface in surfaces if surface["box"][2] == w), default=w)
    if surfaces:
        samples = [margins(y, left, right) for y in range(h)]
    unknown = [not first or not last for first, last in samples]
    edge_colours = [_median(side) for pair in samples for side in pair if side]
    base_colour = _background_mode(edge_colours) if edge_colours else canvas_colour(canvas, (0, 0, w, h))
    rows = []
    for y, (first, last) in enumerate(samples):
        candidates = [_median(side) for side in (first, last) if side]
        if len(candidates) == 2 and _far(*candidates, BORDER_TOLERANCE):
            supported = [candidate for candidate in candidates if not _far(candidate, base_colour, BORDER_TOLERANCE)]
            if supported:
                rows.append(supported[0])
            else:
                points = [px[x, y] for x in range(left, right, GRID) if not excluded(x, y)]
                rows.append(max(candidates, key=lambda candidate: sum(not _far(point, candidate, BORDER_TOLERANCE) for point in points)))
        elif candidates:
            rows.append(_median(candidates))
        else:
            rows.append(base_colour)
    smooth = []
    for y in range(h):
        values = [rows[at] for at in range(max(0, y - 3), min(h, y + 4)) if not unknown[at]]
        smooth.append(_median(values) if values else rows[y])
    sides = []
    disagreeing = []
    for y in range(h):
        first, last = samples[y]
        if first and last:
            differs = _far(_median(first), _median(last), BAND_TOLERANCE)
            disagreeing.append(differs)
            if y % 4 == 0:
                sides.append(differs)
        else:
            disagreeing.append(False)
    light = [sum(c) / 3 for c in smooth]
    trusted = [colour for colour, uncertain in zip(smooth, unknown, strict=True) if not uncertain]
    base = statistics.median(sum(colour) / 3 for colour in trusted or smooth)
    colour = _median(trusted or smooth)
    bands = []
    for start, end in _spans([not unknown[y] and abs(v - base) > BAND_TOLERANCE for y, v in enumerate(light)], 1):
        bands.append({"from": round(start / h, 3), "to": round((end + 1) / h, 3), "colour": hex_colour(_median(smooth[start : end + 1]))})
    varies_across = bool(surfaces) or sum(sides) / max(len(sides), 1) > ACROSS_SHARE
    out = Image.new("RGB", (w, h))
    for y in range(h):
        out.paste(smooth[y], (0, y, w, y + 1))
    for surface in surfaces:
        out.paste(tuple(bytes.fromhex(surface["colour"][1:])), tuple(surface["box"]))
        for y, (first, last) in enumerate(native_samples):
            if first and last and not _far(_median(first), _median(last), BORDER_TOLERANCE) and not _far(_median(first), smooth[y], BORDER_TOLERANCE):
                out.paste(smooth[y], (surface["box"][0], y, surface["box"][2], y + 1))
    kind = "image" if bands or varies_across or any(unknown) else "colour"
    finding = {"kind": kind, "colour": hex_colour(colour), "bands": bands, "varies_across": varies_across, "corners": radius}
    finding["side_disagreement"] = [
        {
            "rows": [start, end + 1],
            "left": hex_colour(_median([_median(samples[y][0]) for y in range(start, end + 1) if samples[y][0]])),
            "right": hex_colour(_median([_median(samples[y][1]) for y in range(start, end + 1) if samples[y][1]])),
        }
        for start, end in _spans(disagreeing, RUN_MIN)
        if end - start + 1 >= RUN_MIN
    ]
    if surfaces:
        finding["side_surfaces"] = surfaces
    if excludes:
        finding["sample_excludes"] = [list(box) for box in excludes]
        finding["sampling_uncertainty"] = [{"rows": [start, end + 1], "reason": "insufficient_unmasked_margin_samples"} for start, end in _spans(unknown, 1)]
    image, finding = _background_overlays(out, finding, chosen_surfaces, canvas)
    return _matted(image, radius, matte), finding


def _matted(image: Image.Image, radius: dict[str, int], matte: str | None) -> Image.Image:
    if not matte or not any(radius.values()):
        return image
    colour = parse_colour(matte)
    w, h = image.size
    px = image.load()
    for y in range(h):
        left = max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))
        right = max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))
        for x in range(min(left, w)):
            px[x, y] = colour
        for x in range(max(0, w - right), w):
            px[x, y] = colour
    return image


def _background_choices(surfaces: list[dict] | None, size: tuple[int, int]) -> list[dict]:
    if surfaces is None:
        return []
    if not isinstance(surfaces, list):
        raise ProjectError("background surfaces must be a list of shape and paint mappings")
    return [_surface_choice(surface, size) for surface in surfaces]


def _surface_mask(surface: dict) -> tuple[Box, Image.Image]:
    points = surface.get("points")
    bounds = (
        (min(point[0] for point in points), min(point[1] for point in points), max(point[0] for point in points), max(point[1] for point in points))
        if points
        else tuple(surface["box"])
    )
    left, top, right, bottom = bounds
    mask = Image.new("L", (right - left, bottom - top))
    draw = ImageDraw.Draw(mask)
    edges = list(pairwise([*points, points[0]])) if points else []
    for y in range(top, bottom):
        middle = y + 0.5
        if points:
            crossings = sorted(
                first[0] + (middle - first[1]) * (last[0] - first[0]) / (last[1] - first[1])
                for first, last in edges
                if (first[1] <= middle < last[1]) or (last[1] <= middle < first[1])
            )
            spans = list(zip(crossings[::2], crossings[1::2], strict=True))
        else:
            x0, x1 = left, right
            for index, radius in enumerate(surface["radius"]):
                upper = index < 2
                center_y = top + radius if upper else bottom - radius
                if radius and abs(middle - center_y) < radius and (middle < center_y if upper else middle > center_y):
                    inset = radius - math.sqrt(radius * radius - (middle - center_y) ** 2)
                    if index in (1, 2):
                        x1 = min(x1, right - inset)
                    else:
                        x0 = max(x0, left + inset)
            spans = [(x0, x1)]
        for start, end in spans:
            first, last = max(left, math.ceil(start - 0.5)), min(right, math.ceil(end - 0.5))
            if first < last:
                draw.rectangle((first - left, y - top, last - left - 1, y - top), fill=255)
    return bounds, mask


def _surface_paint(surface: dict, bounds: Box) -> Image.Image:
    left, top, right, bottom = bounds
    size = (right - left, bottom - top)
    if "colour" in surface:
        return Image.new("RGB", size, parse_colour(surface["colour"]))
    gradient = surface["gradient"]
    first, last = gradient["from"], gradient["to"]
    length = math.hypot(last[0] - first[0], last[1] - first[1])
    dx, dy = (last[0] - first[0]) / length, (last[1] - first[1]) / length
    stops = [(at, parse_colour(colour)) for at, colour in gradient["stops"]]

    def colour_at(x, y):
        position = min(1.0, max(0.0, ((x + 0.5 - first[0]) * dx + (y + 0.5 - first[1]) * dy) / length))
        for (start, colour), (end, other) in pairwise(stops):
            if position <= end:
                fraction = (position - start) / (end - start)
                return tuple(round(value + (after - value) * fraction) for value, after in zip(colour, other, strict=True))
        return stops[-1][1]

    if dx == 0:
        image = Image.new("RGB", size)
        for y in range(top, bottom):
            image.paste(colour_at(left, y), (0, y - top, size[0], y - top + 1))
        return image
    if dy == 0:
        row = bytes(channel for x in range(left, right) for channel in colour_at(x, top))
        return Image.frombytes("RGB", (size[0], 1), row).resize(size, Image.Resampling.NEAREST)
    return Image.frombytes("RGB", size, bytes(channel for y in range(top, bottom) for x in range(left, right) for channel in colour_at(x, y)))


def _background_overlays(image: Image.Image, finding: dict, surfaces: list[dict], canvas: Image.Image) -> tuple[Image.Image, dict]:
    painted = Image.new("L", image.size)
    for surface in surfaces:
        bounds, mask = _surface_mask(surface)
        image.paste(_surface_paint(surface, bounds), bounds[:2], mask)
        painted.paste(255, bounds, mask)
    if surfaces:
        finding["chosen_surfaces"] = surfaces
    w, h = image.size
    finding["varies_down"] = ImageChops.difference(image, image.crop((0, 0, w, 1)).resize((w, h), Image.Resampling.NEAREST)).getbbox() is not None
    if surfaces:
        finding["varies_across"] = ImageChops.difference(image, image.crop((0, 0, 1, h)).resize((w, h), Image.Resampling.NEAREST)).getbbox() is not None
        finding["kind"] = "image" if any(low != high for low, high in image.getextrema()) else "colour"
        colour = canvas_colour(image, (0, 0, w, h))
        finding["colour"] = hex_colour(colour)
        rows = [image.crop((0, y, w, y + 1)) for y in range(h)]
        horizontal = [all(low == high for low, high in row.getextrema()) and _far(row.getpixel((0, 0)), colour, BAND_TOLERANCE) for row in rows]
        finding["bands"] = [
            {
                "from": round(start / h, 3),
                "to": round((end + 1) / h, 3),
                "colour": hex_colour(_median([rows[y].getpixel((0, 0)) for y in range(start, end + 1)])),
            }
            for start, end in _spans(horizontal, 1)
        ]
        px = image.load()
        samples = [tuple([px[x, y] for x in span] for span in (range(min(MARGIN, w)), range(max(0, w - MARGIN), w))) for y in range(h)]
        side_surfaces = _background_sides(image, samples, lambda x, y: False)
        finding.pop("side_surfaces", None)
        if side_surfaces:
            finding["side_surfaces"] = side_surfaces
        if "sampling_uncertainty" in finding:
            uncertain = {y for entry in finding["sampling_uncertainty"] for y in range(*entry["rows"])}
            remaining = [y in uncertain and painted.crop((0, y, w, y + 1)).getextrema() != (255, 255) for y in range(h)]
            finding["sampling_uncertainty"] = [
                {"rows": [start, end + 1], "reason": "insufficient_unmasked_margin_samples"} for start, end in _spans(remaining, 1)
            ]
    if any(low != high for low, high in image.getextrema()):
        finding["kind"] = "image"
    if "side_surfaces" in finding:
        visible = _rounded_side_surfaces(canvas, image, _visible_side_surfaces(image, finding.pop("side_surfaces")))
        if visible:
            finding["side_surfaces"] = visible
    return image, finding


def _rounded_side_surfaces(canvas: Image.Image, image: Image.Image, surfaces: list[dict]) -> list[dict]:
    px = canvas.load()
    for surface in surfaces:
        left, top, right, bottom = surface["box"]
        colour = parse_colour(surface["colour"])
        on_left = left == 0
        inner, step = (right - 1, -1) if on_left else (left, 1)
        limit = min(CORNER_MAX, right - left, bottom - top)
        upper = _arc(px, (inner, top), (step, 1), colour, limit) if top > 0 else 0
        lower = _arc(px, (inner, bottom - 1), (step, -1), colour, limit) if bottom < canvas.height else 0
        radius = [0, upper, lower, 0] if on_left else [upper, 0, 0, lower]
        if any(radius):
            surface["radius"] = radius
            outside = ImageChops.invert(_surface_mask({"box": surface["box"], "radius": radius})[1])
            for y in range(top, bottom):
                backing = image.getpixel((right, y) if on_left else (left - 1, y))
                image.paste(backing, (left, y, right, y + 1), outside.crop((0, y - top, right - left, y - top + 1)))
    return surfaces


def _arc(px, corner: tuple[int, int], direction: tuple[int, int], colour: tuple, limit: int) -> int:
    x, y = corner

    def inset(row: int) -> int:
        depth = 0
        while depth < limit and _far(px[x + depth * direction[0], y + row * direction[1]], colour, BORDER_TOLERANCE):
            depth += 1
        return depth

    straight = inset(limit - 1)
    return next((row for row in range(limit) if inset(row) <= straight), 0)


def _visible_side_surfaces(image: Image.Image, surfaces: list[dict]) -> list[dict]:
    visible = []
    for surface in surfaces:
        left, top, right, bottom = surface["box"]
        patch = image.crop((left, top, right, bottom))
        tone = Image.new("RGB", patch.size, parse_colour(surface["colour"]))
        red, green, blue = ImageChops.difference(patch, tone).split()
        matches = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda distance: 255 if distance <= BORDER_TOLERANCE else 0)
        for start, end in _spans(matches.getprojection()[1], 1):
            bounds = matches.crop((0, start, patch.width, end + 1)).getbbox()
            visible.append({"box": [left + bounds[0], top + start, left + bounds[2], top + end + 1], "colour": surface["colour"]})
    return visible


def _background_mode(colours: list[tuple]) -> tuple:
    buckets = {}
    for colour in colours:
        buckets.setdefault(tuple(channel // QUANTUM for channel in colour), []).append(colour)
    return _median(max(buckets.values(), key=len))


def _background_sides(canvas: Image.Image, samples: list[tuple], excluded) -> list[dict]:
    w, h = canvas.size
    px = canvas.load()
    tones = [[_median(pair[side]) for pair in samples if pair[side]] for side in (0, 1)]
    if not all(tones):
        return []
    colours = [_background_mode(side) for side in tones]
    if not _far(*colours, BORDER_TOLERANCE):
        return []
    found = []
    shares = [_share(canvas, (0, 0, w, h), colour, BORDER_TOLERANCE) for colour in colours]
    for side, colour in enumerate(colours):
        if shares[side] > CENTRE or shares[side] >= shares[1 - side]:
            continue
        rows = [y for y in range(0, h, GRID) if samples[y][side] and not _far(_median(samples[y][side]), colour, BORDER_TOLERANCE)]
        if len(rows) < CANVAS_MIN_SHARE * len(range(0, h, GRID)):
            continue
        support = []
        for depth in range(int(CENTRE * w) + MARGIN):
            x = depth if side == 0 else w - depth - 1
            if not 0 <= x < w:
                break
            values = [px[x, y] for y in rows if not excluded(x, y)]
            support.append(sum(not _far(value, colour, BORDER_TOLERANCE) for value in values) / max(len(values), 1))
        edge = next((depth for depth in range(MARGIN, len(support) - RUN_MIN + 1) if max(support[depth : depth + RUN_MIN]) < CANVAS_MIN_SHARE), None)
        if edge is None or not MARGIN < edge <= CENTRE * w:
            continue
        beyond = min(w - 1, edge + MARGIN) if side == 0 else max(0, w - edge - MARGIN - 1)
        outside = [px[beyond, y] for y in rows if not excluded(beyond, y)]
        if not outside or not _far(_median(outside), colour, BORDER_TOLERANCE):
            continue
        inner = max(0, edge - RUN_MIN) if side == 0 else min(w - 1, w - edge + RUN_MIN - 1)
        outer = min(w - 1, edge + RUN_MIN) if side == 0 else max(0, w - edge - RUN_MIN - 1)
        transition = [[px[x, y] for y in rows if not excluded(x, y)] for x in (inner, outer)]
        if not all(transition) or not _far(_median(transition[0]), _median(transition[1]), BORDER_TOLERANCE):
            continue
        box = [0, 0, edge, h] if side == 0 else [w - edge, 0, w, h]
        found.append({"box": box, "colour": hex_colour(colour)})
    return found
