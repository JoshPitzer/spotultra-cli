import statistics

from PIL import Image

from ..constants import (
    BORDER_TOLERANCE,
    CONTENT_TOLERANCE,
    FRAME_TOLERANCE,
    RUN_MIN,
    Box,
)
from ..shades import is_far, median_colour


def canvas_surround(image: Image.Image, box: Box) -> bool:
    w, h = image.size
    left, top, right, bottom = box
    if not (left and top and right < w and bottom < h):
        return False
    px = image.load()
    exterior = median_colour([px[x, y] for x in range(w) for y in (0, h - 1)] + [px[x, y] for y in range(h) for x in (0, w - 1)])
    chrome_end = 0
    if is_far(px[0, 0], exterior, FRAME_TOLERANCE):
        chrome = px[0, 0]
        while chrome_end < top and is_far(px[0, chrome_end], exterior, FRAME_TOLERANCE):
            if any(is_far(px[x, chrome_end], chrome, FRAME_TOLERANCE) for x in range(w)):
                chrome_end = 0
                break
            chrome_end += 1
        if chrome_end and top - chrome_end < RUN_MIN:
            return False
    outside = ((0, chrome_end, w, top), (0, bottom, w, h), (0, top, left, bottom), (right, top, w, bottom))
    if all(not is_far(px[x, y], exterior, FRAME_TOLERANCE) for x0, y0, x1, y1 in outside for y in range(y0, y1) for x in range(x0, x1)):
        return True
    lines = ([px[x, y] for y in range(chrome_end, top)] for x in range(w))
    if not all(_shadow_line(line, exterior) for line in lines):
        return False
    lines = ([px[x, y] for y in range(h - 1, bottom - 1, -1)] for x in range(w))
    if not all(_shadow_line(line, exterior) for line in lines):
        return False
    return all(
        _shadow_line([px[x, y] for x in range(left)], exterior) and _shadow_line([px[x, y] for x in range(w - 1, right - 1, -1)], exterior)
        for y in range(top, bottom)
    )


def _shadow_line(line: list[tuple], exterior: tuple) -> bool:
    if all(not is_far(pixel, exterior, FRAME_TOLERANCE) for pixel in line):
        return True
    darkest = 0
    previous = None
    for pixel in line:
        attenuation = [outside - current for outside, current in zip(exterior, pixel, strict=True)]
        if min(attenuation) < -BORDER_TOLERANCE or max(attenuation) - min(attenuation) > FRAME_TOLERANCE:
            return False
        depth = statistics.mean(attenuation)
        if depth + BORDER_TOLERANCE < darkest or (previous is not None and is_far(pixel, previous, CONTENT_TOLERANCE)):
            return False
        darkest = max(darkest, depth)
        previous = pixel
    return True
