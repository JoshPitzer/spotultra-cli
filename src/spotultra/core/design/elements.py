from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .constants import (
    BACKING_SHARE,
    BLOCK_LIMIT,
    BLOCK_TOLERANCE,
    CONTENT_TOLERANCE,
    MARK_LIMIT,
    MARK_SHARE,
    MARK_SIZE_SHARE,
    OUTLINE_COVER,
    QUANTUM,
    RUN_MIN,
    STROKE_SHARE,
    SURROUND_SHARE,
    Box,
    constants_data,
    records,
)
from .geometry import inside
from .measure import block_gap, content_blocks, content_mask, far_mask
from .shades import colour_distance, dominant, hex_colour, median_colour, near_mask


def measured(canvas: Image.Image, back: Image.Image, layer: Image.Image, region: Box) -> dict:
    reference, backing = _reference(canvas, back, region)
    found = _outermost(_blocks(_content(canvas, layer, region, reference), region, block_gap(canvas.size)))
    return {"backing": backing, "found": len(found), "boxes": found[:BLOCK_LIMIT]}


def look(canvas: Image.Image, box: Box) -> dict:
    keys = records()["element"]
    patch = canvas.crop(box).convert("RGB")
    points = _points(patch)
    fill = dominant(points)
    outside = [point for strip in _strips(canvas, box) for point in _points(canvas.crop(strip).convert("RGB"))]
    around = dominant(outside) if outside else fill
    if _cover(patch, around) > _cover(patch, fill):
        fill = around
    found = {keys["fill"]: hex_colour(fill), keys["around"]: hex_colour(around)}
    marked = far_mask(patch, Image.new("RGB", patch.size, fill), BLOCK_TOLERANCE)
    outline = _outline(patch, fill, around)
    if outline:
        found[keys["outline"]] = hex_colour(outline)
        marked = ImageChops.multiply(marked, far_mask(patch, Image.new("RGB", patch.size, outline), BLOCK_TOLERANCE))
    marks = [point for point, far in zip(points, marked.tobytes(), strict=True) if far]
    if marks:
        found[keys["ink"]] = hex_colour(_stroke(marks, fill))
    return found


def _cover(patch: Image.Image, colour: tuple) -> int:
    return near_mask(patch, colour, BLOCK_TOLERANCE).histogram()[255]


def parts(canvas: Image.Image, layer: Image.Image, box: Box) -> list[list[int]]:
    patch = canvas.crop(box).convert("RGB")
    mask = _content(canvas, layer, box, Image.new("RGB", patch.size, dominant(_points(patch))))
    width, height = mask.size
    rim = [(x, y) for x in range(width) for y in (0, height - 1)] + [(x, y) for y in range(height) for x in (0, width - 1)]
    frame = ImageChops.multiply(mask, near_mask(patch, dominant([patch.getpixel(point) for point in rim]), BLOCK_TOLERANCE))
    for point in rim:
        if frame.getpixel(point) == 255:
            ImageDraw.floodfill(frame, point, 128)
    mask = ImageChops.multiply(mask, frame.point(lambda value: 0 if value == 128 else 255))
    corners = [(x, y) for x in (box[0], box[2] - 1) for y in (box[1], box[3] - 1)]
    inner = [
        found
        for found in _blocks(mask, box, block_gap(mask.size))
        if (width - found[2] + found[0] >= RUN_MIN or height - found[3] + found[1] >= RUN_MIN)
        and not any(found[0] <= x < found[2] and found[1] <= y < found[3] for x, y in corners)
    ]
    return _outermost(inner)[:BLOCK_LIMIT]


def marks(canvas: Image.Image, layer: Image.Image, box: Box) -> list[dict]:
    patch = canvas.crop(box).convert("RGB")
    size = max(constants_data()["elements"]["mark_filter_min"], round(min(patch.size) * MARK_SIZE_SHARE)) | 1
    solid = _content(canvas, layer, box, Image.new("RGB", patch.size, dominant(_points(patch)))).filter(ImageFilter.MinFilter(size))
    points = [point for point, kept in zip(_points(patch), solid.tobytes(), strict=True) if kept]
    buckets: dict[tuple, list] = {}
    for point in points:
        buckets.setdefault(tuple(c // QUANTUM for c in point), []).append(point)
    shades: list[list] = []
    for held in sorted(buckets.values(), key=len, reverse=True):
        colour = dominant(held)
        home = next((shade for shade in shades if colour_distance(shade[0], colour) <= CONTENT_TOLERANCE), None)
        if home is None:
            shades.append([colour, len(held)])
        else:
            home[1] += len(held)
    ranked = sorted(shades, key=lambda shade: shade[1], reverse=True)[:MARK_LIMIT]
    share, keys = constants_data()["precision"]["share"], records()["mark"]
    return [
        {keys["colour"]: hex_colour(colour), keys["share"]: round(count / len(points), share)} for colour, count in ranked if count >= MARK_SHARE * len(points)
    ]


def _outline(patch: Image.Image, fill: tuple, beyond: tuple) -> tuple | None:
    width, height = patch.size
    depth = min(max(1, round(min(patch.size) * SURROUND_SHARE)), width, height)
    lines: list[tuple] = []
    for index, side in enumerate(((0, 0, width, depth), (0, height - depth, width, height), (0, 0, depth, height), (width - depth, 0, width, height))):
        band = patch.crop(side)
        far = far_mask(band, Image.new("RGB", band.size, fill), BLOCK_TOLERANCE)
        along = far.getprojection()[index // 2]
        if sum(along) < OUTLINE_COVER * len(along):
            return None
        lines += [point for point, marked in zip(_points(band), far.tobytes(), strict=True) if marked]
    colour = _stroke(lines, fill)
    blended = all(min(a, b) - BLOCK_TOLERANCE <= c <= max(a, b) + BLOCK_TOLERANCE for a, b, c in zip(fill, beyond, colour, strict=True))
    return None if blended else colour


def _stroke(points: list[tuple], fill: tuple) -> tuple[int, int, int]:
    ranked = sorted(points, key=lambda point: colour_distance(point, fill), reverse=True)
    kept = ranked[: max(1, round(len(ranked) * STROKE_SHARE))]
    colour = dominant(kept)
    if 2 * sum(colour_distance(point, colour) <= BLOCK_TOLERANCE for point in kept) >= len(kept):
        return colour
    reach = colour_distance(kept[0], fill) - BLOCK_TOLERANCE
    return median_colour([point for point in kept if colour_distance(point, fill) >= reach])


def _reference(canvas: Image.Image, back: Image.Image, region: Box) -> tuple[Image.Image, dict]:
    points: list[tuple] = []
    matched = 0
    for strip in _strips(canvas, region):
        seen = canvas.crop(strip).convert("RGB")
        points += _points(seen)
        matched += far_mask(seen, back.crop(strip), BLOCK_TOLERANCE).histogram()[0]
    references, keys = constants_data()["elements"]["references"], records()["backing"]
    if not points or matched >= BACKING_SHARE * len(points):
        return back.crop(region).convert("RGB"), {keys["reference"]: references["background"]}
    colour = dominant(points)
    return Image.new("RGB", (region[2] - region[0], region[3] - region[1]), colour), {
        keys["reference"]: references["surround"],
        keys["colour"]: hex_colour(colour),
    }


def _strips(canvas: Image.Image, box: Box) -> list[Box]:
    left, top, right, bottom = box
    width, height = canvas.size
    surround = max(1, round(min(canvas.size) * SURROUND_SHARE))
    strips = (
        (left, max(0, top - surround), right, top),
        (left, bottom, right, min(height, bottom + surround)),
        (max(0, left - surround), top, left, bottom),
        (right, top, min(width, right + surround), bottom),
    )
    return [strip for strip in strips if strip[0] < strip[2] and strip[1] < strip[3]]


def _content(canvas: Image.Image, layer: Image.Image, box: Box, reference: Image.Image) -> Image.Image:
    opaque = layer.getchannel("A").crop(box).point(lambda value: 255 if value == 255 else 0)
    return ImageChops.multiply(content_mask(canvas.crop(box).convert("RGB"), reference), opaque)


def _blocks(mask: Image.Image, box: Box, gap: int) -> list[list[int]]:
    return [found for found in content_blocks(mask, box[:2], gap) if min(found[2] - found[0], found[3] - found[1]) >= RUN_MIN]


def _outermost(blocks: list[list[int]]) -> list[list[int]]:
    return [found for found in blocks if not any(other != found and inside(found, other) for other in blocks)]


def _points(image: Image.Image) -> list[tuple]:
    data = image.tobytes()
    return [tuple(data[at : at + 3]) for at in range(0, len(data), 3)]
