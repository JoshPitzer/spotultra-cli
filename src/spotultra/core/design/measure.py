from PIL import Image, ImageChops, ImageFilter

from ...errors import ProjectError
from . import backing
from .constants import (
    BLOCK_GAP_SHARE,
    BLOCK_LIMIT,
    BLOCK_TOLERANCE,
    CONTENT_TOLERANCE,
    GRID,
    LOOK_MAX_SCALE,
    LOOK_TARGET,
    QUANTUM,
    RUN_MIN,
    UNCOVERED_LIMIT,
    Box,
)
from .framing.cleanup import clean_frame_corners
from .framing.frames import _edge_lines, framed_box
from .geometry import _spans
from .margins.background import background
from .shades import _far, _median, canvas_colour, hex_colour, near_mask


def frame(image: Image.Image, canvas: Box, candidate: dict | None = None) -> dict:
    w, h = image.size
    depths = (canvas[0], w - canvas[2], canvas[1], h - canvas[3])
    out = {}
    for side, (line, limit), depth in zip(("left", "right", "top", "bottom"), _edge_lines(image), depths, strict=True):
        out[side] = {"runs": runs([line(d) for d in range(max(depth, limit // 2))]), "canvas_at": depth}
    if candidate is None:
        candidate = {}
        framed_box(image, canvas_colour(image, (0, 0, w, h)), candidate)
    out["frame_candidate"] = candidate
    cleaned, cleanup = clean_frame_corners(image, canvas, candidate)
    out["corner_cleanup"] = cleanup
    if cleanup.get("explicit_frame"):
        out["background_preview"] = background(cleaned, cleanup.get("corners"), cleanup)[1]
    return out


def line(image: Image.Image, row: int | None, column: int | None, box: Box) -> dict:
    px = image.load()
    if row is not None:
        if not box[1] <= row < box[3]:
            within = " within --box" if box[3] - box[1] < image.size[1] else ""
            raise ProjectError(f"--row {row}: outside the image's rows 0 to {image.size[1] - 1}{within}")
        start, colours = box[0], [px[x, row] for x in range(box[0], box[2])]
        along = {"row": row, "from": box[0], "to": box[2]}
    else:
        if not box[0] <= column < box[2]:
            within = " within --box" if box[2] - box[0] < image.size[0] else ""
            raise ProjectError(f"--column {column}: outside the image's columns 0 to {image.size[0] - 1}{within}")
        start, colours = box[1], [px[column, y] for y in range(box[1], box[3])]
        along = {"column": column, "from": box[1], "to": box[3]}
    return {**along, "tolerance": QUANTUM, "runs": [{**run, "from": run["from"] + start, "to": run["to"] + start} for run in runs(colours)]}


def runs(colours: list[tuple]) -> list[dict]:
    found: list[dict] = []
    for i, colour in enumerate(colours):
        if found and not _far(colour, found[-1]["first"], QUANTUM):
            found[-1]["to"] = i + 1
            found[-1]["points"].append(colour)
        else:
            found.append({"from": i, "to": i + 1, "first": colour, "points": [colour]})
    out: list[dict] = []
    for run in found:
        short = run["to"] - run["from"] < RUN_MIN
        last = out[-1] if out else None
        joins = last is not None and (last["mixed"] if short else not last["mixed"] and not _far(_median(run["points"]), _median(last["points"]), QUANTUM))
        if joins:
            last["to"] = run["to"]
            last["points"] += run["points"]
        else:
            out.append({"from": run["from"], "to": run["to"], "points": run["points"], "mixed": short})
    return [{"from": r["from"], "to": r["to"], **({"mixed": True} if r["mixed"] else {}), "colour": hex_colour(_median(r["points"]))} for r in out]


def region(image: Image.Image, back: Image.Image | None, box: Box, *, compare_background: bool = False, profile_axis: str | None = None) -> dict:
    px = image.load()
    bp = back.load() if back is not None else None
    x0, y0, x1, y1 = box
    points = [(x, y) for y in range(y0, y1, 2) for x in range(x0, x1, 2)]
    buckets: dict[tuple, list] = {}
    estimates: dict[tuple, list] = {}
    different = difference_total = 0
    for x, y in points:
        pixel = px[x, y]
        buckets.setdefault(tuple(c // QUANTUM for c in pixel), []).append(pixel)
        if bp is not None:
            estimate = bp[x, y]
            if compare_background:
                difference = max(abs(a - b) for a, b in zip(pixel, estimate, strict=True))
                different += difference > CONTENT_TOLERANCE
                estimates.setdefault(tuple(c // QUANTUM for c in estimate), []).append(estimate)
                difference_total += difference
            else:
                different += _far(pixel, estimate, CONTENT_TOLERANCE)
    top = sorted(buckets.values(), key=len, reverse=True)[:3]
    colours = [{"colour": hex_colour(_median(group)), "share": round(len(group) / len(points), 3)} for group in top]
    patch = image.crop(box).convert("RGB")
    source = Image.new("RGB", patch.size, _median(top[0]))
    red, green, blue = ImageChops.difference(patch, source).split()
    contrast = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    reference = back.crop(box).convert("RGB") if back is not None else source
    mask = content_mask(patch, reference)
    foreign = mask.getbbox()
    content_box = [foreign[0] + x0, foreign[1] + y0, foreign[2] + x0, foreign[3] + y0] if foreign else None
    edges = {"left": 0, "top": 0, "right": patch.width, "bottom": patch.height}
    touches = [side for index, (side, edge) in enumerate(edges.items()) if foreign and foreign[index] == edge]
    gap = block_gap(image.size)
    blocks = content_blocks(mask, (x0, y0), gap)
    threshold = contrast.getextrema()[1] / 4
    samples = contrast.load()
    activity = [any(samples[x, y] > 0 and samples[x, y] >= threshold for x in range(patch.width)) for y in range(patch.height)]
    band_height = max((last - first + 1 for first, last in _spans(activity, 1)), default=0)
    out = {
        "box": list(box),
        "width": x1 - x0,
        "height": y1 - y0,
        "colours": colours,
        "content_box": content_box,
        "content_touches": touches,
        "content_blocks": blocks[:BLOCK_LIMIT],
        "content_block_count": len(blocks),
        "content_block_gap": gap,
        "content_tolerance": BLOCK_TOLERANCE,
        "content_reference": "background" if back is not None else "dominant-colour",
        "contrast_band_height": band_height,
        "contrast_band_threshold": threshold,
    }
    if profile_axis:
        out["content_profile"] = profile(mask, (x0, y0), profile_axis)
    if back is not None:
        held = surface(patch, reference, _median(top[0]), (x0, y0), gap, profile_axis)
        if held:
            out["surface"] = held
    if bp is not None:
        out["content_share"] = round(different / len(points), 3)
        if compare_background:
            out["background_comparison"] = {
                "source_colour": colours[0]["colour"],
                "estimated_colour": hex_colour(_median(max(estimates.values(), key=len))),
                "mean_max_channel_difference": round(difference_total / len(points), 2),
            }
    return out


def surface(patch: Image.Image, reference: Image.Image, colour: tuple, origin: tuple[int, int], gap: int, profile_axis: str | None = None) -> dict | None:
    fitted = backing.fit(patch)
    held = fitted["image"] if fitted else Image.new("RGB", patch.size, tuple(int(c) for c in colour))
    covered = ImageChops.invert(far_mask(patch, held, BLOCK_TOLERANCE))
    apart = ImageChops.multiply(covered, far_mask(patch, reference, BLOCK_TOLERANCE))
    mask = content_mask(patch, held)
    mistaken = ImageChops.multiply(content_mask(patch, reference), ImageChops.invert(mask)).histogram()[255]
    if 2 * apart.histogram()[255] <= covered.histogram()[255] and not 0 < mask.histogram()[255] <= mistaken:
        return None
    found = mask.getbbox()
    blocks = content_blocks(mask, origin, gap)
    varies = bool(fitted and fitted["varies"])
    out = {
        "colour": hex_colour(fitted["colour"] if fitted else colour),
        "content_reference": "linear-gradient" if varies else "dominant-colour",
        **({"corners": dict(zip(("top_left", "top_right", "bottom_left", "bottom_right"), map(hex_colour, fitted["corners"]), strict=True))} if varies else {}),
        "content_box": [found[0] + origin[0], found[1] + origin[1], found[2] + origin[0], found[3] + origin[1]] if found else None,
        "content_blocks": blocks[:BLOCK_LIMIT],
        "content_block_count": len(blocks),
    }
    if profile_axis:
        out["content_profile"] = profile(mask, origin, profile_axis)
    return out


def far_mask(image: Image.Image, reference: Image.Image, tolerance: int) -> Image.Image:
    red, green, blue = ImageChops.difference(image.convert("RGB"), reference.convert("RGB")).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value > tolerance else 0)


def content_mask(image: Image.Image, reference: Image.Image) -> Image.Image:
    return _accompanied(far_mask(image, reference, BLOCK_TOLERANCE))


def block_gap(size: tuple[int, int]) -> int:
    return max(3, round(min(size) * BLOCK_GAP_SHARE)) | 1


def profile(mask: Image.Image, origin: tuple[int, int], axis: str) -> list[dict]:
    rows = axis == "rows"
    out: list[dict] = []
    for index in range(mask.height if rows else mask.width):
        strip = mask.crop((0, index, mask.width, index + 1) if rows else (index, 0, index + 1, mask.height))
        bounds = strip.getbbox()
        extent = None if bounds is None else [bounds[0] + origin[0], bounds[2] + origin[0]] if rows else [bounds[1] + origin[1], bounds[3] + origin[1]]
        at = index + (origin[1] if rows else origin[0])
        if out and out[-1]["extent"] == extent:
            out[-1][axis][1] = at + 1
        else:
            out.append({axis: [at, at + 1], "extent": extent})
    return [{axis: entry[axis], **({"from": entry["extent"][0], "to": entry["extent"][1]} if entry["extent"] else {"empty": True})} for entry in out]


def _accompanied(mask: Image.Image) -> Image.Image:
    second_highest = RUN_MIN * RUN_MIN - 2
    return ImageChops.multiply(mask, mask.filter(ImageFilter.RankFilter(RUN_MIN, second_highest)))


def coverage(image: Image.Image, back: Image.Image) -> dict:
    far = far_mask(image, back, CONTENT_TOLERANCE)
    out = {"share": round(1 - far.histogram()[255] / (image.width * image.height), 3), "tolerance": CONTENT_TOLERANCE}
    px, missing = image.convert("RGB").load(), far.load()
    points = [(x, y) for y in range(0, image.height, GRID) for x in range(0, image.width, GRID)]
    buckets: dict[tuple, list] = {}
    for x, y in points:
        if missing[x, y]:
            buckets.setdefault(tuple(c // QUANTUM for c in px[x, y]), []).append(px[x, y])
    uncovered = []
    for group in sorted(buckets.values(), key=len, reverse=True)[:UNCOVERED_LIMIT]:
        colour = _median(group)
        box = ImageChops.multiply(near_mask(image, colour, QUANTUM), far).getbbox()
        uncovered.append({"colour": hex_colour(colour), "share": round(len(group) / len(points), 3), "box": list(box) if box else None})
    out["uncovered"] = uncovered
    return out


def content_blocks(mask: Image.Image, origin: tuple[int, int], gap: int) -> list[list[int]]:
    joined = mask.filter(ImageFilter.MaxFilter(gap))
    step = max(1, gap // 4)
    grid = joined.resize((max(1, joined.width // step), max(1, joined.height // step)), Image.Resampling.BOX).point(lambda value: 255 if value == 255 else 0)
    cells = grid.load()
    seen = set()
    found = []
    for gy in range(grid.height):
        for gx in range(grid.width):
            if not cells[gx, gy] or (gx, gy) in seen:
                continue
            stack, bounds = [(gx, gy)], [gx, gy, gx, gy]
            seen.add((gx, gy))
            while stack:
                x, y = stack.pop()
                bounds = [min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y)]
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if 0 <= nx < grid.width and 0 <= ny < grid.height and cells[nx, ny] and (nx, ny) not in seen:
                        seen.add((nx, ny))
                        stack.append((nx, ny))
            left, top = bounds[0] * step, bounds[1] * step
            coarse = (left, top, min(mask.width, (bounds[2] + 1) * step), min(mask.height, (bounds[3] + 1) * step))
            tight = mask.crop(coarse).getbbox()
            if tight:
                found.append(
                    [coarse[0] + tight[0] + origin[0], coarse[1] + tight[1] + origin[1], coarse[0] + tight[2] + origin[0], coarse[1] + tight[3] + origin[1]]
                )
    return sorted(found, key=lambda box: -(box[2] - box[0]) * (box[3] - box[1]))


def look(image: Image.Image, box: Box) -> Image.Image:
    crop = image.crop(box)
    scale = min(LOOK_MAX_SCALE, max(1, -(-LOOK_TARGET // max(crop.size))))
    return crop.resize((crop.size[0] * scale, crop.size[1] * scale), Image.Resampling.NEAREST) if scale > 1 else crop
