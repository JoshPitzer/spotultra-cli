import math

from PIL import Image

from ....errors import ProjectError
from ..constants import (
    BORDER_TOLERANCE,
    DIAGONAL,
    MARGIN,
    RING_RATIO,
    Box,
    framing_data,
    messages,
    records,
)
from ..shades import is_far, median_colour, parse_colour
from . import boxes as box_parsing


def validate_radius(radius: int, size: tuple[int, int]) -> int:
    if type(radius) is not int or not 0 <= radius <= min(size) // 2:
        raise ProjectError(messages()["rounding"]["radius"].format(limit=min(size) // 2))
    return radius


def rounded_canvas(image: Image.Image, box: Box, radius: int) -> tuple[Image.Image, dict]:
    width, height = box[2] - box[0], box[3] - box[1]
    validate_radius(radius, (width, height))
    canvas = box_parsing.crop(image, box).convert("RGB")
    px = canvas.load()
    held = records()
    keys, corner_names, region_keys = held["frame_cleanup"], held["corner_names"], held["cleanup_region"]
    starts = {
        corner_names["top_left"]: (0, 0, 1, 1),
        corner_names["top_right"]: (width - 1, 0, -1, 1),
        corner_names["bottom_left"]: (0, height - 1, 1, -1),
        corner_names["bottom_right"]: (width - 1, height - 1, -1, -1),
    }
    metadata = {
        keys["explicit_frame"]: True,
        keys["chosen"]: True,
        keys["radius"]: radius,
        keys["corners"]: dict.fromkeys(starts, radius),
        keys["matte"]: framing_data()["matte"],
        keys["removed_pixels"]: 0,
        keys["regions"]: [],
        keys["sample_excludes"]: [],
        keys["uncertain"]: [],
    }
    matte = parse_colour(metadata[keys["matte"]])
    for name, (x0, y0, sx, sy) in starts.items():
        masked, changed = [], 0
        for v in range(radius):
            inset = max(0, math.ceil(radius - (radius**2 - (radius - v - 0.5) ** 2) ** 0.5 - 0.5))
            for u in range(inset):
                point = (x0 + u * sx, y0 + v * sy)
                changed += px[point] != matte
                px[point] = matte
                masked.append(point)
        if masked:
            bounds = [min(x for x, _ in masked), min(y for _, y in masked), max(x for x, _ in masked) + 1, max(y for _, y in masked) + 1]
            metadata[keys["regions"]].append({region_keys["corner"]: name, region_keys["box"]: bounds, region_keys["removed_pixels"]: changed})
            metadata[keys["sample_excludes"]].append(bounds)
            metadata[keys["removed_pixels"]] += changed
    return canvas, metadata


def corners(canvas: Image.Image) -> dict[str, int]:
    w, h = canvas.size
    px = canvas.load()
    names = records()["corner_names"]
    starts = {
        names["top_left"]: (0, 0, 1, 1),
        names["top_right"]: (w - 1, 0, -1, 1),
        names["bottom_left"]: (0, h - 1, 1, -1),
        names["bottom_right"]: (w - 1, h - 1, -1, -1),
    }
    out = {}
    for name, (x0, y0, sx, sy) in starts.items():
        base = px[x0, y0]
        edge_reach = max(1, min(w, h) // 2 + 1)
        reach = max(1, math.ceil((edge_reach - 1) * DIAGONAL) + 1)
        across = next((d for d in range(1, edge_reach) if is_far(px[x0 + d * sx, y0], base, BORDER_TOLERANCE)), None)
        down = next((d for d in range(1, edge_reach) if is_far(px[x0, y0 + d * sy], base, BORDER_TOLERANCE)), None)
        if across is None or down is None or max(across, down) > RING_RATIO * min(across, down):
            out[name] = 0
            continue
        own = (
            median_colour([px[x0 + d * sx, y0] for d in range(across, min(across + MARGIN, w))]),
            median_colour([px[x0, y0 + d * sy] for d in range(down, min(down + MARGIN, h))]),
        )
        depth = next((d for d in range(1, reach) if any(not is_far(px[x0 + d * sx, y0 + d * sy], c, BORDER_TOLERANCE) for c in own)), None)
        radius = round(depth / DIAGONAL) if depth is not None else 0
        out[name] = radius if radius >= max(across, down) and all(is_far(base, c, BORDER_TOLERANCE) for c in own) else 0
    return out
