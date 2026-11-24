from PIL import Image

from ..constants import (
    BORDER_TOLERANCE,
    CANVAS_MIN_SHARE,
    GRID,
    MARGIN,
    QUANTUM,
    RUN_MIN,
    records,
)
from ..shades import hex_colour, is_far, median_colour


def background_mode(colours: list[tuple]) -> tuple:
    buckets = {}
    for colour in colours:
        buckets.setdefault(tuple(channel // QUANTUM for channel in colour), []).append(colour)
    return median_colour(max(buckets.values(), key=len))


def background_sides(canvas: Image.Image, samples: list[tuple], excluded) -> list[dict]:
    w, h = canvas.size
    px = canvas.load()
    keys = records()["surface"]
    tones = [[median_colour(pair[side]) for pair in samples if pair[side]] for side in (0, 1)]
    if not all(tones):
        return []
    colours = [background_mode(side) for side in tones]
    if not is_far(*colours, BORDER_TOLERANCE):
        return []
    found = []
    for side, colour in enumerate(colours):
        rows = [y for y in range(0, h, GRID) if samples[y][side] and not is_far(median_colour(samples[y][side]), colour, BORDER_TOLERANCE)]
        if len(rows) < CANVAS_MIN_SHARE * len(range(0, h, GRID)):
            continue
        support = []
        for depth in range(w):
            x = depth if side == 0 else w - depth - 1
            if not 0 <= x < w:
                break
            values = [px[x, y] for y in rows if not excluded(x, y)]
            support.append(sum(not is_far(value, colour, BORDER_TOLERANCE) for value in values) / max(len(values), 1))
        edge = next((depth for depth in range(MARGIN, len(support) - RUN_MIN + 1) if max(support[depth : depth + RUN_MIN]) < CANVAS_MIN_SHARE), None)
        if edge is None or not MARGIN < edge < w - MARGIN:
            continue
        if any(value >= CANVAS_MIN_SHARE for value in support[edge + RUN_MIN :]):
            continue
        beyond = min(w - 1, edge + MARGIN) if side == 0 else max(0, w - edge - MARGIN - 1)
        outside = [px[beyond, y] for y in rows if not excluded(beyond, y)]
        if not outside or not is_far(median_colour(outside), colour, BORDER_TOLERANCE):
            continue
        inner = max(0, edge - RUN_MIN) if side == 0 else min(w - 1, w - edge + RUN_MIN - 1)
        outer = min(w - 1, edge + RUN_MIN) if side == 0 else max(0, w - edge - RUN_MIN - 1)
        transition = [[px[x, y] for y in rows if not excluded(x, y)] for x in (inner, outer)]
        if not all(transition) or not is_far(median_colour(transition[0]), median_colour(transition[1]), BORDER_TOLERANCE):
            continue
        box = [0, 0, edge, h] if side == 0 else [w - edge, 0, w, h]
        found.append({keys["box"]: box, keys["colour"]: hex_colour(colour)})
    if len(found) == 2 and found[0][keys["box"]][2] >= found[1][keys["box"]][0]:
        return [min(found, key=lambda surface: surface[keys["box"]][2] - surface[keys["box"]][0])]
    return found
