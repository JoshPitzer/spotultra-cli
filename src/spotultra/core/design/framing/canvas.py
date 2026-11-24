from PIL import Image

from ..constants import (
    CANVAS_EDGES,
    CANVAS_GAP_SHARE,
    CANVAS_LEVEL,
    CANVAS_MIN_SHARE,
    CANVAS_TOLERANCE,
    CENTRE,
    CONTENT_GAP_SHARE,
    CONTENT_LEVEL,
    FRAME_TOLERANCE,
    MARGIN,
    Box,
    framing_data,
)
from ..geometry import outer_span
from ..shades import canvas_colour, colour_share, is_white, line_shares, median_colour, near_mask, tone
from . import frames as frame_finding
from . import surround as surrounding


def canvas_box(image: Image.Image, diagnostics: dict | None = None) -> Box:
    return canvas_choice(image, diagnostics)[0]


def canvas_choice(image: Image.Image, diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]]:
    w, h = image.size
    colour = canvas_colour(image, (0, 0, w, h))
    dominant = colour
    framed = frame_finding.framed_box(image, colour, diagnostics)
    if framed:
        return framed
    if is_white(colour):
        candidate = tone(image, (0, 0, w, h))
        box = _canvas_bounds(image, candidate)
        left, top, right, bottom = box
        edges = (
            (left, top, min(left + MARGIN, right), bottom),
            (max(left, right - MARGIN), top, right, bottom),
            (left, top, right, min(top + MARGIN, bottom)),
            (left, max(top, bottom - MARGIN), right, bottom),
        )
        if sum(colour_share(image, edge, candidate, CANVAS_TOLERANCE) > CANVAS_MIN_SHARE for edge in edges) < CANVAS_EDGES:
            white_box, content = _canvas_bounds(image, colour), content_box(image)
            box = (min(white_box[0], content[0]), min(white_box[1], content[1]), max(white_box[2], content[2]), max(white_box[3], content[3]))
        else:
            colour = candidate
    else:
        box = _canvas_bounds(image, colour)
    if box != (0, 0, w, h) and ((box[2] - box[0]) * (box[3] - box[1]) < CANVAS_MIN_SHARE * w * h or not surrounding.canvas_surround(image, box)):
        return (0, 0, w, h), dominant
    return box, colour


def _canvas_bounds(image: Image.Image, colour: tuple[int, int, int]) -> Box:
    w, h = image.size
    if min(w, h) == 1:
        return 0, 0, w, h
    near = near_mask(image, colour, CANVAS_TOLERANCE)
    box = (int(w * CENTRE), int(h * CENTRE), int(w * (1 - CENTRE)), int(h * (1 - CENTRE)))
    for _ in range(framing_data()["limits"]["bounds_passes"]):
        rows = line_shares(near.crop((box[0], 0, box[2], h)), True)
        cols = line_shares(near.crop((0, box[1], w, box[3])), False)
        top, bottom = outer_span(rows, CANVAS_LEVEL, int(h * CANVAS_GAP_SHARE))
        left, right = outer_span(cols, CANVAS_LEVEL, int(w * CANVAS_GAP_SHARE))
        box = (left, top, right + 1, bottom + 1)
    return box


def content_box(image: Image.Image) -> Box:
    w, h = image.size
    px = image.load()
    border = [px[x, 0] for x in range(w)] + [px[x, h - 1] for x in range(w)] + [px[0, y] for y in range(h)] + [px[w - 1, y] for y in range(h)]
    frame = median_colour(border)
    far = near_mask(image, frame, FRAME_TOLERANCE).point(lambda value: 255 - value)
    rows = line_shares(far, True)
    cols = line_shares(far, False)
    top, bottom = outer_span(rows, CONTENT_LEVEL, int(h * CONTENT_GAP_SHARE))
    left, right = outer_span(cols, CONTENT_LEVEL, int(w * CONTENT_GAP_SHARE))
    return left, top, right + 1, bottom + 1
