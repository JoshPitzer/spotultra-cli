import statistics
from pathlib import Path

from PIL import Image

from ..errors import ProjectError

CANVAS_FILE = "canvas-content.png"
BACKGROUND_FILE = "canvas-background.png"
LAYERS = ("header", "navigation", "slicers", "chart-area")
MARGIN = 12
FRAME_TOLERANCE = 14
FRAME_LEVEL = 0.3
GROW_TOLERANCE = 6
CONTENT_TOLERANCE = 18
ACTIVITY_LEVEL = 0.02
BAND_GAP = 12
BAND_TOLERANCE = 8
WHITE = 250
WHITE_LEVEL = 0.15
WHITE_GAP = 20
PANEL_MIN_HEIGHT = 60
THIN_SHARE = 0.12
THIN_GAP = 20
GROUP_GAP = 60
NAVIGATION_GAP_SHARE = 0.15
HEADER_PAD = 20
LAYER_PAD = 15
PANEL_PAD = 8
Box = tuple[int, int, int, int]


def load(path: Path) -> Image.Image:
    try:
        return Image.open(path).convert("RGB")
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: not an image Pillow can read: {e}") from None


def hex_colour(colour: tuple[int, int, int]) -> str:
    return "#" + "".join(f"{c:02X}" for c in colour)


def parse_box(text: str, size: tuple[int, int]) -> Box:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4 or not all(p.lstrip("-").isdigit() for p in parts):
        raise ProjectError(f"--box {text!r}: four whole numbers, left,top,right,bottom in pixels of the image")
    left, top, right, bottom = (int(p) for p in parts)
    if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        raise ProjectError(f"--box {text!r}: must lie within the image ({size[0]} x {size[1]}) with left < right and top < bottom")
    return left, top, right, bottom


def canvas_box(image: Image.Image) -> Box:
    w, h = image.size
    px = image.load()
    border = [px[x, 0] for x in range(w)] + [px[x, h - 1] for x in range(w)] + [px[0, y] for y in range(h)] + [px[w - 1, y] for y in range(h)]
    frame = _median(border)
    rows = [sum(_far(px[x, y], frame, FRAME_TOLERANCE) for x in range(0, w, 2)) / (w / 2) for y in range(h)]
    cols = [sum(_far(px[x, y], frame, FRAME_TOLERANCE) for y in range(0, h, 2)) / (h / 2) for x in range(w)]
    top, bottom = _outer(rows, FRAME_LEVEL)
    left, right = _outer(cols, FRAME_LEVEL)
    inner = (max(left, 0), max(top, 0), min(right + 1, w), min(bottom + 1, h))
    column = lambda x: _median([px[x, y] for y in range(inner[1], inner[3], 4)])  # noqa: E731
    row = lambda y: _median([px[x, y] for x in range(inner[0], inner[2], 4)])  # noqa: E731
    left = _grow(inner[0], -1, 0, column, column(0))
    right = _grow(inner[2] - 1, 1, w - 1, column, column(w - 1)) + 1
    top = _grow(inner[1], -1, 0, row, row(0))
    bottom = _grow(inner[3] - 1, 1, h - 1, row, row(h - 1)) + 1
    return left, top, right, bottom


def _grow(start: int, step: int, limit: int, line, frame: tuple) -> int:
    at = start
    while at != limit and _far(line(at + step), frame, GROW_TOLERANCE):
        at += step
    return at


def crop(image: Image.Image, box: Box) -> Image.Image:
    return image.crop(box)


def background(canvas: Image.Image) -> tuple[Image.Image, dict]:
    w, h = canvas.size
    px = canvas.load()
    edges = list(range(2, 2 + MARGIN)) + list(range(w - 2 - MARGIN, w - 2))
    rows = [_median([px[x, y] for x in edges]) for y in range(h)]
    smooth = [_median(rows[max(0, y - 3) : y + 4]) for y in range(h)]
    across = [_median([px[x, y] for y in list(range(2, 8)) + list(range(h - 8, h - 2))]) for x in range(0, w, 4)]
    light = [sum(c) / 3 for c in smooth]
    base = statistics.median(light)
    colour = _median(smooth)
    bands = []
    for start, end in _spans([abs(v - base) > BAND_TOLERANCE for v in light], 1):
        bands.append({"from": round(start / h, 3), "to": round((end + 1) / h, 3), "colour": hex_colour(_median(smooth[start : end + 1]))})
    varies_across = max(sum(c) / 3 for c in across) - min(sum(c) / 3 for c in across) > BAND_TOLERANCE
    out = Image.new("RGB", (w, h))
    for y in range(h):
        out.paste(smooth[y], (0, y, w, y + 1))
    kind = "image" if bands or varies_across else "colour"
    return out, {"kind": kind, "colour": hex_colour(colour), "bands": bands, "varies_across": varies_across}


def layer_boxes(canvas: Image.Image, back: Image.Image) -> dict[str, Box | None]:
    w, h = canvas.size
    px, bp = canvas.load(), back.load()
    rows = [sum(_far(px[x, y], bp[x, y], CONTENT_TOLERANCE) for x in range(0, w, 2)) / (w / 2) for y in range(h)]
    bands = _spans([v > ACTIVITY_LEVEL for v in rows], BAND_GAP)
    boxes: dict[str, Box | None] = dict.fromkeys(LAYERS)
    if not bands:
        return boxes
    head = bands[0]
    cols = [sum(_far(px[x, y], bp[x, y], CONTENT_TOLERANCE) for y in range(head[0], head[1] + 1)) / (head[1] - head[0] + 1) for x in range(w)]
    groups = _spans([v > ACTIVITY_LEVEL for v in cols], GROUP_GAP)
    top, bottom = max(head[0] - HEADER_PAD, 0), min(head[1] + HEADER_PAD, h)
    if len(groups) > 1 and groups[1][0] - groups[0][1] > NAVIGATION_GAP_SHARE * w:
        boxes["header"] = (0, top, min(groups[0][1] + 2 * HEADER_PAD, w), bottom)
        boxes["navigation"] = (max(groups[1][0] - 2 * HEADER_PAD, 0), top, w, bottom)
    else:
        boxes["header"] = (0, top, w, bottom)
    white = [sum(min(px[x, y]) > WHITE for x in range(0, w, 2)) / (w / 2) for y in range(h)]
    panels = [(a, b) for a, b in _spans([v > WHITE_LEVEL for v in white], WHITE_GAP) if b - a >= PANEL_MIN_HEIGHT]
    thin = [(a, b) for a, b in bands[1:] if b - a < THIN_SHARE * h and not any(pa <= a and b <= pb for pa, pb in panels)]
    thin = _merge(thin, THIN_GAP)
    slicers = next(((a, b) for a, b in reversed(thin) if any(pa > b for pa, _ in panels)), None)
    after = slicers[1] if slicers else head[1]
    charts = [(a, b) for a, b in panels if a > after]
    if slicers:
        boxes["slicers"] = (0, max(slicers[0] - LAYER_PAD, 0), w, min(slicers[1] + LAYER_PAD, h))
    if charts:
        boxes["chart-area"] = (0, max(charts[0][0] - PANEL_PAD, 0), w, min(charts[-1][1] + PANEL_PAD, h))
    return boxes


def cut(canvas: Image.Image, back: Image.Image, box: Box) -> Image.Image:
    out = back.copy()
    out.paste(canvas.crop(box), box[:2])
    return out


def _far(a: tuple, b: tuple, tolerance: int) -> bool:
    return max(abs(a[i] - b[i]) for i in range(3)) > tolerance


def _median(points: list) -> tuple[int, int, int]:
    return tuple(int(statistics.median(p[i] for p in points)) for i in range(3))


def _spans(flags: list[bool], gap: int) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i, flag in enumerate(flags):
        if flag:
            if out and i - out[-1][1] <= gap:
                out[-1][1] = i
            else:
                out.append([i, i])
    return [(a, b) for a, b in out]


def _merge(spans: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in spans:
        if out and a - out[-1][1] <= gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _outer(profile: list[float], level: float) -> tuple[int, int]:
    inside = [i for i, v in enumerate(profile) if v > level]
    if not inside:
        return 0, len(profile) - 1
    return inside[0], inside[-1]
