import math
from itertools import pairwise

from PIL import Image, ImageChops, ImageDraw

from ..constants import (
    BAND_TOLERANCE,
    BORDER_TOLERANCE,
    MARGIN,
    Box,
    constants_data,
    records,
)
from ..geometry import flag_spans
from ..shades import canvas_colour, hex_colour, is_far, median_colour, parse_colour
from . import sides as side_reading


def _surface_mask(surface: dict) -> tuple[Box, Image.Image]:
    keys = records()["surface"]
    points = surface.get(keys["points"])
    bounds = (
        (min(point[0] for point in points), min(point[1] for point in points), max(point[0] for point in points), max(point[1] for point in points))
        if points
        else tuple(surface[keys["box"]])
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
            for index, radius in enumerate(surface[keys["radius"]]):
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
    keys, gradient_keys = records()["surface"], records()["gradient"]
    if keys["colour"] in surface:
        return Image.new("RGB", size, parse_colour(surface[keys["colour"]]))
    gradient = surface[keys["gradient"]]
    first, last = gradient[gradient_keys["from"]], gradient[gradient_keys["to"]]
    length = math.hypot(last[0] - first[0], last[1] - first[1])
    dx, dy = (last[0] - first[0]) / length, (last[1] - first[1]) / length
    stops = [(at, parse_colour(colour)) for at, colour in gradient[gradient_keys["stops"]]]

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


def background_overlays(image: Image.Image, finding: dict, surfaces: list[dict], canvas: Image.Image) -> tuple[Image.Image, dict]:
    held = constants_data()
    kinds, share = held["margins"]["kinds"], held["precision"]["share"]
    names = records()
    keys, band, uncertainty = names["target"], names["band"], names["sampling_uncertainty"]
    painted = Image.new("L", image.size)
    for surface in surfaces:
        bounds, mask = _surface_mask(surface)
        image.paste(_surface_paint(surface, bounds), bounds[:2], mask)
        painted.paste(255, bounds, mask)
    if surfaces:
        finding[keys["chosen_surfaces"]] = surfaces
    w, h = image.size
    finding[keys["varies_down"]] = ImageChops.difference(image, image.crop((0, 0, w, 1)).resize((w, h), Image.Resampling.NEAREST)).getbbox() is not None
    if surfaces:
        finding[keys["varies_across"]] = ImageChops.difference(image, image.crop((0, 0, 1, h)).resize((w, h), Image.Resampling.NEAREST)).getbbox() is not None
        finding[keys["kind"]] = kinds["image"] if any(low != high for low, high in image.getextrema()) else kinds["colour"]
        colour = canvas_colour(image, (0, 0, w, h))
        finding[keys["colour"]] = hex_colour(colour)
        rows = [image.crop((0, y, w, y + 1)) for y in range(h)]
        horizontal = [all(low == high for low, high in row.getextrema()) and is_far(row.getpixel((0, 0)), colour, BAND_TOLERANCE) for row in rows]
        finding[keys["bands"]] = [
            {
                band["from"]: round(start / h, share),
                band["to"]: round((end + 1) / h, share),
                band["colour"]: hex_colour(median_colour([rows[y].getpixel((0, 0)) for y in range(start, end + 1)])),
            }
            for start, end in flag_spans(horizontal, 1)
        ]
        px = image.load()
        samples = [tuple([px[x, y] for x in span] for span in (range(min(MARGIN, w)), range(max(0, w - MARGIN), w))) for y in range(h)]
        side_surfaces = side_reading.background_sides(image, samples, lambda x, y: False)
        finding.pop(keys["side_surfaces"], None)
        if side_surfaces:
            finding[keys["side_surfaces"]] = side_surfaces
        if keys["sampling_uncertainty"] in finding:
            uncertain = {y for entry in finding[keys["sampling_uncertainty"]] for y in range(*entry[uncertainty["rows"]])}
            remaining = [y in uncertain and painted.crop((0, y, w, y + 1)).getextrema() != (255, 255) for y in range(h)]
            finding[keys["sampling_uncertainty"]] = [
                {uncertainty["rows"]: [start, end + 1], uncertainty["reason"]: held["margins"]["reasons"]["insufficient_unmasked_margin_samples"]}
                for start, end in flag_spans(remaining, 1)
            ]
    if any(low != high for low, high in image.getextrema()):
        finding[keys["kind"]] = kinds["image"]
    if keys["side_surfaces"] in finding:
        visible = _rounded_side_surfaces(canvas, image, _visible_side_surfaces(image, finding.pop(keys["side_surfaces"])))
        if visible:
            finding[keys["side_surfaces"]] = visible
    return image, finding


def _rounded_side_surfaces(canvas: Image.Image, image: Image.Image, surfaces: list[dict]) -> list[dict]:
    px = canvas.load()
    keys = records()["surface"]
    for surface in surfaces:
        left, top, right, bottom = surface[keys["box"]]
        colour = parse_colour(surface[keys["colour"]])
        on_left = left == 0
        inner, step = (right - 1, -1) if on_left else (left, 1)
        limit = max(1, min(right - left, bottom - top) // 2)
        upper = _arc(px, (inner, top), (step, 1), colour, limit) if top > 0 else 0
        lower = _arc(px, (inner, bottom - 1), (step, -1), colour, limit) if bottom < canvas.height else 0
        radius = [0, upper, lower, 0] if on_left else [upper, 0, 0, lower]
        if any(radius):
            surface[keys["radius"]] = radius
            outside = ImageChops.invert(_surface_mask({keys["box"]: surface[keys["box"]], keys["radius"]: radius})[1])
            for y in range(top, bottom):
                backing = image.getpixel((right, y) if on_left else (left - 1, y))
                image.paste(backing, (left, y, right, y + 1), outside.crop((0, y - top, right - left, y - top + 1)))
    return surfaces


def _arc(px, corner: tuple[int, int], direction: tuple[int, int], colour: tuple, limit: int) -> int:
    x, y = corner

    def inset(row: int) -> int:
        depth = 0
        while depth < limit and is_far(px[x + depth * direction[0], y + row * direction[1]], colour, BORDER_TOLERANCE):
            depth += 1
        return depth

    straight = inset(limit - 1)
    return next((row for row in range(limit) if inset(row) <= straight), 0)


def _visible_side_surfaces(image: Image.Image, surfaces: list[dict]) -> list[dict]:
    visible = []
    keys = records()["surface"]
    for surface in surfaces:
        left, top, right, bottom = surface[keys["box"]]
        patch = image.crop((left, top, right, bottom))
        tone = Image.new("RGB", patch.size, parse_colour(surface[keys["colour"]]))
        red, green, blue = ImageChops.difference(patch, tone).split()
        matches = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda distance: 255 if distance <= BORDER_TOLERANCE else 0)
        for start, end in flag_spans(matches.getprojection()[1], 1):
            bounds = matches.crop((0, start, patch.width, end + 1)).getbbox()
            visible.append({keys["box"]: [left + bounds[0], top + start, left + bounds[2], top + end + 1], keys["colour"]: surface[keys["colour"]]})
    return visible
