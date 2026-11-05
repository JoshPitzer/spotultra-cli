import statistics
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageFilter

from ..errors import ProjectError

CANVAS_FILE = "canvas-content.png"
BACKGROUND_FILE = "canvas-background.png"
LAYERS = ("header", "navigation", "figures", "slicers", "chart-area", "controls")
MARGIN = 12
CORNER_MAX = 64
DIAGONAL = 1 - 2**-0.5
FRAME_TOLERANCE = 14
FRAME_LEVEL = 0.3
CANVAS_TOLERANCE = 3
QUANTUM = 4
CANVAS_LEVEL = 0.02
RING_RATIO = 3
CENTRE = 0.25
CANVAS_MIN_SHARE = 0.6
LINE_MAX = 4
BORDER_TOLERANCE = 6
LOOK_SCALE = 2
LOOK_MIN = 2000
RUN_MIN = 3
CONTENT_LEVEL = 0.05
CONTENT_GAP_SHARE = 0.4
GIANT_WIDTH = 0.9
GIANT_HEIGHT = 0.3
MIN_SPAN_SHARE = 0.02
CANVAS_GAP_SHARE = 0.3
CONTENT_TOLERANCE = 18
ACTIVITY_LEVEL = 0.02
BAND_GAP = 12
BAND_MIN = 8
EDGE_SHARE = 0.1
BAND_TOLERANCE = 8
ACROSS_SHARE = 0.1
WHITE = 250
LIGHTER = 4
TINT = 4
BLOCK = 8
BLOCK_TINT = 1.5
BLOCK_LEVEL = 0.5
STRIP_ASPECT = 5
STRIP_HEIGHT = 0.5
GRID = 4
LABEL_MAX = 24
GREY_SPREAD = 12
THIN_SHARE = 0.15
PANEL_GAP = 6
PANEL_MIN_WIDTH = 40
PANEL_LEVEL = 0.3
DARKER = 40
INK = 110
CONTRAST = 100
TEXT_SPREAD = 60
INK_LEVEL = 0.02
BIG_TEXT_SHARE = 0.017
FIGURE_TEXT_SHARE = 0.025
FIGURE_RATIO = 1.5
FIGURE_PIECES = 3
FIGURE_WIDTH = 0.8
FIGURE_FILL = 0.05
SMALL_TEXT = 5
SIDEBAR_LEVEL = 0.6
SHRINK = 4
EDGE = 40
CONTROL_WIDTH = (0.015, 0.15)
CONTROL_HEIGHT = (0.015, 0.07)
CLOSED = 0.5
HOLLOW = 0.35
ROW_ALIGN = 0.5
ROW_SPACING = 2.0
SIZE_ALIKE = 1.5
SIDEBAR_WIDTH_SHARE = 0.25
SIDEBAR_HEIGHT_SHARE = 0.7
GROUP_GAP = 60
LINE_OVERLAP = 0.5
SPECK = 16
BOX_HEIGHT = 20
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
    return canvas_choice(image)[0]


def canvas_choice(image: Image.Image) -> tuple[Box, tuple[int, int, int]]:
    w, h = image.size
    px = image.load()
    colour = canvas_colour(image, (0, 0, w, h))
    framed = framed_box(image, colour)
    if framed:
        return framed
    if _white(colour):
        colour = tone(image, (0, 0, w, h))
    box = (int(w * CENTRE), int(h * CENTRE), int(w * (1 - CENTRE)), int(h * (1 - CENTRE)))
    for _ in range(2):
        rows = [sum(not _far(px[x, y], colour, CANVAS_TOLERANCE) for x in range(box[0], box[2], 2)) / ((box[2] - box[0]) / 2) for y in range(h)]
        cols = [sum(not _far(px[x, y], colour, CANVAS_TOLERANCE) for y in range(box[1], box[3], 2)) / ((box[3] - box[1]) / 2) for x in range(w)]
        top, bottom = _outer(rows, CANVAS_LEVEL, int(h * CANVAS_GAP_SHARE))
        left, right = _outer(cols, CANVAS_LEVEL, int(w * CANVAS_GAP_SHARE))
        box = (left, top, right + 1, bottom + 1)
    if (box[2] - box[0]) * (box[3] - box[1]) < CANVAS_MIN_SHARE * w * h:
        return content_box(image), colour
    return box, colour


def content_box(image: Image.Image) -> Box:
    w, h = image.size
    px = image.load()
    border = [px[x, 0] for x in range(w)] + [px[x, h - 1] for x in range(w)] + [px[0, y] for y in range(h)] + [px[w - 1, y] for y in range(h)]
    frame = _median(border)
    rows = [sum(_far(px[x, y], frame, FRAME_TOLERANCE) for x in range(0, w, 2)) / (w / 2) for y in range(h)]
    cols = [sum(_far(px[x, y], frame, FRAME_TOLERANCE) for y in range(0, h, 2)) / (h / 2) for x in range(w)]
    top, bottom = _outer(rows, CONTENT_LEVEL, int(h * CONTENT_GAP_SHARE))
    left, right = _outer(cols, CONTENT_LEVEL, int(w * CONTENT_GAP_SHARE))
    return left, top, right + 1, bottom + 1


def framed_box(image: Image.Image, colour: tuple[int, int, int]) -> tuple[Box, tuple[int, int, int]] | None:
    w, h = image.size
    own = (colour, tone(image, (0, 0, w, h)))

    def foreign(p: tuple) -> bool:
        return all(_far(p, c, CONTENT_TOLERANCE) for c in own)

    edges, rings, thickness, inside = [], [], [], []
    for line, limit in _edge_lines(image):
        outer = next((d for d in range(limit) if foreign(line(d))), None)
        inner = next((d for d in range(outer, limit) if not foreign(line(d))), None) if outer is not None else None
        if inner is None:
            return None
        edges.append(inner)
        thickness.append(inner - outer)
        rings.append(line((outer + inner) // 2))
        inside.append(line(inner))
    left, right, top, bottom = edges
    box = (left, top, w - right, h - bottom)
    if max(thickness) > RING_RATIO * max(min(thickness), 1):
        return None
    if foreign(canvas_colour(image, box)) or any(_share(image, box, ring, BORDER_TOLERANCE) > CANVAS_LEVEL for ring in rings):
        return None
    return box, _median(inside)


def canvas_colour(image: Image.Image, box: Box) -> tuple[int, int, int]:
    return _dominant(image, box, True)


def tone(image: Image.Image, box: Box) -> tuple[int, int, int]:
    return _dominant(image, box, False)


def _dominant(image: Image.Image, box: Box, white: bool) -> tuple[int, int, int]:
    px = image.load()
    buckets: dict[tuple, list] = {}
    for y in range(box[1], box[3], 6):
        for x in range(box[0], box[2], 6):
            p = px[x, y]
            if not white and _white(p):
                continue
            buckets.setdefault(tuple(c // QUANTUM for c in p), []).append(p)
    if not buckets:
        return _median([px[x, y] for y in range(box[1], box[3], 6) for x in range(box[0], box[2], 6)])
    return _median(max(buckets.values(), key=len))


def _share(image: Image.Image, box: Box, colour: tuple, tolerance: int) -> float:
    px = image.load()
    points = [(x, y) for y in range(box[1], box[3], 6) for x in range(box[0], box[2], 6)]
    return sum(not _far(px[x, y], colour, tolerance) for x, y in points) / max(len(points), 1)


def _white(p: tuple) -> bool:
    return min(p) > WHITE


def crop(image: Image.Image, box: Box) -> Image.Image:
    return image.crop(box)


def corners(canvas: Image.Image) -> dict[str, int]:
    w, h = canvas.size
    px = canvas.load()
    own = (canvas_colour(canvas, (0, 0, w, h)), tone(canvas, (0, 0, w, h)))
    starts = {"top_left": (0, 0, 1, 1), "top_right": (w - 1, 0, -1, 1), "bottom_left": (0, h - 1, 1, -1), "bottom_right": (w - 1, h - 1, -1, -1)}
    out = {}
    for name, (x0, y0, sx, sy) in starts.items():
        base = px[x0, y0]
        reach = min(CORNER_MAX, w, h)
        depth = next((d for d in range(1, reach) if any(not _far(px[x0 + d * sx, y0 + d * sy], c, BORDER_TOLERANCE) for c in own)), None)
        out[name] = round(depth / DIAGONAL) if depth is not None and all(_far(base, c, BORDER_TOLERANCE) for c in own) else 0
    return out


def _in_corner(radius: dict[str, int], w: int, h: int, x: int, y: int) -> bool:
    left = max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))
    right = max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))
    return x < left or x >= w - right


def _inset(radius: int, at: int) -> int:
    if radius <= 0 or at >= radius:
        return 0
    return int(radius - (radius**2 - (radius - at) ** 2) ** 0.5) + 2


def background(canvas: Image.Image) -> tuple[Image.Image, dict]:
    w, h = canvas.size
    px = canvas.load()
    radius = corners(canvas)
    rows = []
    for y in range(h):
        left = 2 + max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))
        right = w - 2 - max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))
        rows.append(_median([px[x, y] for x in list(range(left, left + MARGIN)) + list(range(right - MARGIN, right))]))
    smooth = [_median(rows[max(0, y - 3) : y + 4]) for y in range(h)]
    sides = []
    for y in range(0, h, 4):
        left = 2 + max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))
        right = w - 2 - max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))
        first, last = _median([px[x, y] for x in range(left, left + MARGIN)]), _median([px[x, y] for x in range(right - MARGIN, right)])
        sides.append(abs(sum(first) - sum(last)) / 3 > BAND_TOLERANCE)
    light = [sum(c) / 3 for c in smooth]
    base = statistics.median(light)
    colour = _median(smooth)
    bands = []
    for start, end in _spans([abs(v - base) > BAND_TOLERANCE for v in light], 1):
        bands.append({"from": round(start / h, 3), "to": round((end + 1) / h, 3), "colour": hex_colour(_median(smooth[start : end + 1]))})
    varies_across = sum(sides) / max(len(sides), 1) > ACROSS_SHARE
    out = Image.new("RGB", (w, h))
    for y in range(h):
        out.paste(smooth[y], (0, y, w, y + 1))
    kind = "image" if bands or varies_across else "colour"
    return out, {"kind": kind, "colour": hex_colour(colour), "bands": bands, "varies_across": varies_across, "corners": radius}


def assign(canvas: Image.Image, back: Image.Image, finding: dict | None = None) -> tuple[dict[str, list[Box]], list[dict], list[str]]:
    w, h = canvas.size
    px, bp = canvas.load(), back.load()
    floor = min(base_tone(back)) + LIGHTER
    unsure = [False] * h
    if finding:
        for band in finding.get("bands", []):
            for y in range(int(band["from"] * h), min(int(band["to"] * h) + 1, h)):
                unsure[y] = True
        if finding.get("varies_across"):
            unsure = [True] * h
    tinted = tinted_blocks(canvas, back) if not all(unsure) else {}

    def flat(y: int) -> bool:
        return not unsure[y]

    def by_colour(x: int, y: int) -> bool:
        return _solid(px[x, y], bp[x, y], floor) if flat(y) else _plain(px[x, y], bp[x, y], floor)

    def by_tint(x: int, y: int) -> bool:
        if not flat(y):
            return False
        bx, by = x // BLOCK, y // BLOCK
        own, under = sum(px[x, y]) / 3, sum(bp[x, y]) / 3
        means = (tinted.get(near) for near in ((bx, by), (bx - 1, by), (bx + 1, by), (bx, by - 1), (bx, by + 1)))
        return any(mean is not None and abs(own - mean) < abs(own - under) for mean in means)

    def solid(x: int, y: int) -> bool:
        return by_colour(x, y) or by_tint(x, y)

    layers: dict[str, list[Box]] = {name: [] for name in LAYERS}
    warnings: list[str] = []
    giants: list[Box] = []
    sides = sidebars(canvas.size, solid)
    layers["navigation"] += sides
    found: list[Box] = list(sides)
    x0 = max((b[2] for b in sides if b[0] < w // 2), default=0)
    x1 = min((b[0] for b in sides if b[0] >= w // 2), default=w)
    span = range(x0, x1, 2)

    def surface(x: int, y: int) -> bool:
        return _panel(px[x, y], floor) or _tint(px[x, y], bp[x, y])

    radius = corners(canvas)

    def occupied(x: int, y: int) -> bool:
        return not _in_corner(radius, w, h, x, y) and ((flat(y) and _far(px[x, y], bp[x, y], CONTENT_TOLERANCE)) or solid(x, y))

    def described(boxes: list[Box]) -> list[dict]:
        return [{"box": box, "found": "colour" if _share_of(box, surface) > PANEL_LEVEL else "tint"} for box in boxes]

    if not span:
        return layers, described(found), warnings
    rows = [sum((_active(px[x, y], bp[x, y], floor) if flat(y) else by_colour(x, y)) or by_tint(x, y) for x in span) / len(span) for y in range(h)]
    coarse = [(a, b) for a, b in _spans([v > ACTIVITY_LEVEL for v in rows], BAND_GAP) if b - a >= BAND_MIN]
    head = coarse.pop(0) if coarse and coarse[0][1] - coarse[0][0] < THIN_SHARE * h else None
    bands = [sub for band in coarse for sub in solid_bands(occupied, (x0, x1), band)]
    if head:
        lines = lines_of([c for c in components(occupied, (x0, x1), head) if c[2] - c[0] >= SPECK or c[3] - c[1] >= SPECK])
        title = lines[0] if lines else []
        rest = lines[1:]
        for line in rest:
            if _boxes_alike(line):
                layers["slicers"].append(_around(line))
        kept = [c for line in [title, *[line for line in rest if _around(line) not in layers["slicers"]]] for c in line]
        ceiling = min((b[1] for b in layers["slicers"] if title and b[1] >= max(c[3] for c in title)), default=h)
        groups = _merge(sorted((c[0], c[2]) for c in title), GROUP_GAP) if title else []
        pieces = {g: [c for c in title if g[0] <= c[0] and c[2] <= g[1]] for g in groups}
        boxed = [g for g in groups[1:] if _boxes_alike(pieces[g], labelled=True)]
        for g in list(boxed):
            after = next((n for n in groups if n[0] > g[1] and n not in boxed and n[0] - g[1] <= GROUP_GAP * 2 and n[1] - n[0] < PANEL_MIN_WIDTH * 2), None)
            if after:
                boxed.append(after)
        if boxed:
            top, bottom = _rows_of_boxes([c for g in boxed for c in pieces[g]], head, h, ceiling)
            layers["slicers"].append((max(min(g[0] for g in boxed) - HEADER_PAD, x0), top, min(max(g[1] for g in boxed) + HEADER_PAD, x1), bottom))
            kept = [c for c in kept if not any(c in pieces[g] for g in boxed)]
        groups = [g for g in groups if g not in boxed]
        edge = min((g[0] for g in boxed), default=x1)
        if len(groups) > 1 and groups[1][0] - groups[0][1] > NAVIGATION_GAP_SHARE * (x1 - x0) and groups[-1][1] >= x1 - EDGE_SHARE * (x1 - x0):
            own = [c for c in kept if c[0] < groups[1][0]]
            top, bottom = _rows_of_boxes(own, head, h, ceiling)
            layers["header"].append((x0, top, min(groups[0][1] + 2 * HEADER_PAD, x1), bottom))
            top, bottom = _rows_of_boxes([c for c in title if c[0] >= groups[1][0]], head, h, ceiling)
            layers["navigation"].append((max(groups[1][0] - 2 * HEADER_PAD, x0), top, x1, bottom))
        else:
            top, bottom = _rows_of_boxes(kept, head, h, ceiling)
            layers["header"].append((x0, top, min(x1, max(edge - HEADER_PAD, x0 + 1)), bottom))
    bands_found = [(band, panels_in(canvas.size, solid, band, (x0, x1))) for band in bands]
    lone = sum(len(boxes) for _, boxes in bands_found) == 1
    for band, boxes in bands_found:
        if lone and boxes and boxes[0][2] - boxes[0][0] >= GIANT_WIDTH * (x1 - x0) and boxes[0][3] - boxes[0][1] >= GIANT_HEIGHT * h:
            warnings.append(
                f"one panel covers rows {boxes[0][1]} to {boxes[0][3]}: its panels cannot be told from the canvas (white on white), "
                "so nothing in it was assigned; set each layer there with --box, judging by eye"
            )
            giants.append(boxes[0])
            continue
        strips = [b for b in boxes if b[3] - b[1] >= STRIP_HEIGHT * h and b[3] - b[1] > STRIP_ASPECT * (b[2] - b[0])]
        if strips:
            warnings.append(
                f"left out {len(strips)} thin strip{'s' if len(strips) > 1 else ''} taller than half the canvas ({', '.join(str(list(b)) for b in strips)}): "
                "content stacked in a column, not a panel; set the layers there with --box"
            )
        boxes = [b for b in boxes if b not in strips]
        found += boxes
        thin = band[1] - band[0] < THIN_SHARE * h
        for box in boxes:
            if figure_like(canvas, box, h):
                layers["figures"].append(box)
            elif not thin:
                layers["chart-area"].append(box)
            elif text_height(canvas, box) >= BIG_TEXT_SHARE * h:
                layers["figures"].append(box)
            else:
                layers["slicers"].append(box)
    taken = [b for name in ("header", "navigation", "slicers", "figures") for b in layers[name]] + giants
    layers["controls"] = controls(canvas, taken)
    return layers, described(found), warnings


def solid_bands(occupied, within: tuple[int, int], band: tuple[int, int]) -> list[tuple[int, int]]:
    ranges = [(box[1], box[3] - 1) for box in components(occupied, within, band)]
    bands: list[list[int]] = []
    for a, b in sorted(ranges):
        if bands and a <= bands[-1][1]:
            bands[-1][1] = max(bands[-1][1], b)
        else:
            bands.append([a, b])
    joined: list[list[int]] = []
    for span in bands:
        if joined and joined[-1][1] - joined[-1][0] < LABEL_MAX and span[0] - joined[-1][1] <= BAND_GAP:
            joined[-1][1] = span[1]
        else:
            joined.append(span)
    return [(a, b) for a, b in joined if b - a >= BAND_MIN]


def lines_of(boxes: list[Box]) -> list[list[Box]]:
    lines: list[list[Box]] = []
    for box in sorted(boxes, key=lambda b: (b[1], b[0])):
        for line in lines:
            seed = line[0]
            overlap = min(seed[3], box[3]) - max(seed[1], box[1])
            if overlap >= LINE_OVERLAP * min(seed[3] - seed[1], box[3] - box[1]):
                line.append(box)
                break
        else:
            lines.append([box])
    joined: list[list[Box]] = []
    for line in lines:
        last = joined[-1] if joined else None
        if last and max(c[3] - c[1] for c in last) < LABEL_MAX and min(c[1] for c in line) - max(c[3] for c in last) <= BAND_GAP:
            last += line
        else:
            joined.append(list(line))
    return joined


def _rows_of_boxes(boxes: list[Box], band: tuple[int, int], h: int, ceiling: int) -> tuple[int, int]:
    top = max(min((c[1] for c in boxes), default=band[0]) - HEADER_PAD, 0)
    bottom = min(max((c[3] for c in boxes), default=band[1]) + HEADER_PAD, h, ceiling)
    return top, bottom


def _boxes_alike(pieces: list[Box], labelled: bool = False) -> bool:
    boxes = [b for b in pieces if b[2] - b[0] >= PANEL_MIN_WIDTH and b[3] - b[1] >= BOX_HEIGHT]
    labels = [b for b in pieces if b[3] - b[1] < BOX_HEIGHT]
    widths = sorted(b[2] - b[0] for b in boxes)
    alike = any(_alike(a, b) for a, b in pairwise(widths))
    above = any(label[3] <= box[1] + GRID and label[0] < box[2] and label[2] > box[0] for label in labels for box in boxes)
    return alike and (not labelled or above)


def _around(boxes: list[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def components(occupied, within: tuple[int, int], band: tuple[int, int]) -> list[Box]:
    left, right = within
    top, end = band[0], band[1] + 1
    bw, bh = (right - left + GRID - 1) // GRID, (end - top + GRID - 1) // GRID
    grid = [[False] * bw for _ in range(bh)]
    for by in range(bh):
        for bx in range(bw):
            ys = range(top + by * GRID, min(top + by * GRID + GRID, end), 2)
            xs = range(left + bx * GRID, min(left + bx * GRID + GRID, right), 2)
            points = [(x, y) for y in ys for x in xs]
            grid[by][bx] = bool(points) and sum(occupied(x, y) for x, y in points) / len(points) >= BLOCK_LEVEL
    seen = [[False] * bw for _ in range(bh)]
    out: list[Box] = []
    for sy in range(bh):
        for sx in range(bw):
            if seen[sy][sx] or not grid[sy][sx]:
                continue
            first = last = sy
            x_first = x_last = sx
            stack = [(sx, sy)]
            seen[sy][sx] = True
            while stack:
                cx, cy = stack.pop()
                first, last = min(first, cy), max(last, cy)
                x_first, x_last = min(x_first, cx), max(x_last, cx)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < bw and 0 <= ny < bh and not seen[ny][nx] and grid[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            out.append((left + x_first * GRID, top + first * GRID, min(left + x_last * GRID + GRID, right), min(top + last * GRID + GRID, end)))
    return out


def tinted_blocks(canvas: Image.Image, back: Image.Image) -> dict[tuple[int, int], float]:
    w, h = canvas.size
    px, bp = canvas.load(), back.load()
    out: dict[tuple[int, int], float] = {}
    for by in range((h + BLOCK - 1) // BLOCK):
        for bx in range((w + BLOCK - 1) // BLOCK):
            points = [(x, y) for y in range(by * BLOCK, min(by * BLOCK + BLOCK, h), 2) for x in range(bx * BLOCK, min(bx * BLOCK + BLOCK, w), 2)]
            means = [sum(px[x, y][i] for x, y in points) / len(points) for i in range(3)]
            unders = [sum(bp[x, y][i] for x, y in points) / len(points) for i in range(3)]
            if max(means) - min(means) <= GREY_SPREAD and abs(sum(means) - sum(unders)) / 3 >= BLOCK_TINT:
                out[bx, by] = sum(means) / 3
    return out


def base_tone(back: Image.Image) -> tuple[int, int, int]:
    w, h = back.size
    px = back.load()
    rows = [px[w // 2, y] for y in range(h)]
    base = statistics.median(sum(c) / 3 for c in rows)
    kept = [c for c in rows if abs(sum(c) / 3 - base) <= BAND_TOLERANCE]
    buckets: dict[tuple, list] = {}
    for c in kept:
        buckets.setdefault(tuple(v // QUANTUM for v in c), []).append(c)
    return _median(max(buckets.values(), key=len))


def _share_of(box: Box, test) -> float:
    points = [(x, y) for y in range(box[1], box[3], 2) for x in range(box[0], box[2], 2)]
    return sum(test(x, y) for x, y in points) / max(len(points), 1)


def controls(canvas: Image.Image, taken: list[Box]) -> list[Box]:
    w, h = canvas.size
    small = canvas.resize((max(w // SHRINK, 1), max(h // SHRINK, 1)))
    edges = small.convert("L").filter(ImageFilter.FIND_EDGES).load()
    sw, sh = small.size
    seen = [[False] * sw for _ in range(sh)]
    shapes: list[Box] = []
    for sy in range(sh):
        for sx in range(sw):
            if seen[sy][sx] or edges[sx, sy] <= EDGE:
                continue
            x0 = x1 = sx
            y0 = y1 = sy
            stack = [(sx, sy)]
            seen[sy][sx] = True
            while stack:
                cx, cy = stack.pop()
                x0, x1, y0, y1 = min(x0, cx), max(x1, cx), min(y0, cy), max(y1, cy)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < sw and 0 <= ny < sh and not seen[ny][nx] and edges[nx, ny] > EDGE:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            box = (x0 * SHRINK, y0 * SHRINK, (x1 + 1) * SHRINK, (y1 + 1) * SHRINK)
            if _control_sized(box, w, h) and _closed(edges, x0, y0, x1, y1) and _hollow(edges, x0, y0, x1, y1) and not any(_inside(box, t) for t in taken):
                shapes.append(box)
    return _rows_of(sorted(shapes, key=lambda b: (b[1], b[0])))


def _control_sized(box: Box, w: int, h: int) -> bool:
    bw, bh = box[2] - box[0], box[3] - box[1]
    return CONTROL_WIDTH[0] * w <= bw <= CONTROL_WIDTH[1] * w and CONTROL_HEIGHT[0] * h <= bh <= CONTROL_HEIGHT[1] * h


def _closed(edges, x0: int, y0: int, x1: int, y1: int) -> bool:
    border = [(x, y) for x in range(x0, x1 + 1) for y in (y0, y1)] + [(x, y) for y in range(y0, y1 + 1) for x in (x0, x1)]
    return sum(edges[x, y] > EDGE for x, y in border) / len(border) >= CLOSED


def _hollow(edges, x0: int, y0: int, x1: int, y1: int) -> bool:
    inner = [(x, y) for y in range(y0 + 1, y1) for x in range(x0 + 1, x1)]
    return not inner or sum(edges[x, y] > EDGE for x, y in inner) / len(inner) <= HOLLOW


def _inside(box: Box, other: Box) -> bool:
    return other[0] <= box[0] and other[1] <= box[1] and box[2] <= other[2] and box[3] <= other[3]


def _alike(a: int, b: int) -> bool:
    return max(a, b) / max(min(a, b), 1) <= SIZE_ALIKE


def _rows_of(shapes: list[Box]) -> list[Box]:
    rows: list[list[Box]] = []
    for box in shapes:
        height, width = box[3] - box[1], box[2] - box[0]
        for row in rows:
            last = row[-1]
            alike = _alike(height, last[3] - last[1]) and _alike(width, last[2] - last[0])
            aligned = abs((box[1] + box[3]) / 2 - (last[1] + last[3]) / 2) <= ROW_ALIGN * height
            near = 0 <= box[0] - last[2] <= ROW_SPACING * max(box[2] - box[0], last[2] - last[0])
            if alike and aligned and near:
                row.append(box)
                break
        else:
            rows.append([box])
    return [(min(b[0] for b in row), min(b[1] for b in row), max(b[2] for b in row), max(b[3] for b in row)) for row in rows if len(row) >= 2]


def sidebars(size: tuple[int, int], solid) -> list[Box]:
    w, h = size
    rows = range(0, h, 2)
    cols = [sum(solid(x, y) for y in rows) / len(rows) for x in range(w)]
    out: list[Box] = []
    for a, b in _spans([v > SIDEBAR_LEVEL for v in cols], PANEL_GAP):
        at_edge = a <= EDGE_SHARE * w or b >= (1 - EDGE_SHARE) * w
        if at_edge and b - a <= SIDEBAR_WIDTH_SHARE * w and b - a >= PANEL_MIN_WIDTH:
            lines = [sum(solid(x, y) for x in range(a, b + 1, 2)) / ((b - a) // 2 + 1) for y in range(h)]
            runs = _spans([v > PANEL_LEVEL for v in lines], BAND_GAP)
            tallest = max(runs, key=lambda run: run[1] - run[0], default=None)
            if tallest and tallest[1] - tallest[0] >= SIDEBAR_HEIGHT_SHARE * h:
                out.append((a, tallest[0], b + 1, tallest[1] + 1))
    return out


def panels_in(size: tuple[int, int], solid, band: tuple[int, int], within: tuple[int, int] | None = None) -> list[Box]:
    w, _ = size
    a, b = band
    left, right = within or (0, w)
    rows = range(a, b + 1, 2)
    cols = [sum(solid(x, y) for y in rows) / len(rows) for x in range(left, right)]
    out: list[Box] = []
    for x0, x1 in [(c + left, d + left) for c, d in _spans([v > PANEL_LEVEL for v in cols], PANEL_GAP)]:
        if x1 - x0 < PANEL_MIN_WIDTH:
            continue
        lines = [sum(solid(x, y) for x in range(x0, x1 + 1, 2)) / ((x1 - x0) // 2 + 1) for y in range(a, b + 1)]
        runs = [run for run in _spans([v > PANEL_LEVEL for v in lines], 1) if run[1] - run[0] + 1 >= RUN_MIN]
        if runs:
            out.append((x0, a + runs[0][0], x1 + 1, a + runs[-1][1] + 1))
    return out


def text_lines(canvas: Image.Image, box: Box) -> list[dict]:
    px = canvas.load()
    x0, y0, x1, y1 = box
    xs = range(x0, x1, 2)
    base = sum(canvas_colour(canvas, box)) / 3
    rows = [sum(_text(px[x, y], base) for x in xs) / len(xs) for y in range(y0, y1)]
    out = []
    for r0, r1 in _spans([v > INK_LEVEL for v in rows], 1):
        height = r1 - r0 + 1
        cols = [any(_text(px[x, y], base) for y in range(y0 + r0, y0 + r1 + 1, 2)) for x in range(x0, x1)]
        pieces = _spans(cols, height)
        width = (pieces[-1][1] - pieces[0][0] + 1) if pieces else 0
        out.append({"height": height, "pieces": len(pieces), "width": width})
    return out


def text_height(canvas: Image.Image, box: Box) -> int:
    return max((line["height"] for line in text_lines(canvas, box)), default=0)


def figure_like(canvas: Image.Image, box: Box, height: int) -> bool:
    lines = [line for line in text_lines(canvas, box) if line["height"] >= SMALL_TEXT]
    if not lines:
        return False
    big = max(lines, key=lambda line: line["height"])
    rest = [line["height"] for line in lines if line is not big]
    if not rest or big["height"] < FIGURE_TEXT_SHARE * height or big["height"] < FIGURE_RATIO * min(rest):
        return False
    return big["pieces"] <= FIGURE_PIECES and big["width"] <= FIGURE_WIDTH * (box[2] - box[0]) and fill_share(canvas, box) <= FIGURE_FILL


def fill_share(canvas: Image.Image, box: Box) -> float:
    px = canvas.load()
    base = sum(canvas_colour(canvas, box)) / 3
    points = [(x, y) for y in range(box[1], box[3], 2) for x in range(box[0], box[2], 2)]
    return sum(max(px[x, y]) - min(px[x, y]) > GREY_SPREAD and sum(px[x, y]) / 3 < base - DARKER for x, y in points) / max(len(points), 1)


def _text(p: tuple, base: float) -> bool:
    return abs(sum(p) / 3 - base) > CONTRAST and max(p) - min(p) <= TEXT_SPREAD


def render(canvas: Image.Image, back: Image.Image, regions: list[Box], excludes: list[Box]) -> Image.Image:
    out = back.copy()
    for box in regions:
        out.paste(canvas.crop(box), box[:2])
    for box in excludes:
        out.paste(back.crop(box), box[:2])
    return out


def _panel(p: tuple, floor: int) -> bool:
    return min(p) > floor and max(p) - min(p) <= GREY_SPREAD


def _tint(p: tuple, under: tuple) -> bool:
    return max(p) - min(p) <= GREY_SPREAD and abs(sum(p) - sum(under)) >= 3 * TINT


def _active(p: tuple, under: tuple, floor: int) -> bool:
    return _far(p, under, CONTENT_TOLERANCE) or _panel(p, floor) or _tint(p, under)


def _solid(p: tuple, under: tuple, floor: int) -> bool:
    return _panel(p, floor) or _tint(p, under) or abs(sum(p) - sum(under)) / 3 > DARKER


def _plain(p: tuple, under: tuple, floor: int) -> bool:
    return _panel(p, floor) or abs(sum(p) - sum(under)) / 3 > DARKER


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
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _outer(profile: list[float], level: float, gap: int) -> tuple[int, int]:
    least = int(len(profile) * MIN_SPAN_SHARE)
    spans = _merge([(a, b) for a, b in _spans([v > level for v in profile], 1) if b - a >= least], gap)
    if not spans:
        return 0, len(profile) - 1
    return max(spans, key=lambda span: span[1] - span[0])


def _edge_lines(image: Image.Image) -> list[tuple]:
    w, h = image.size
    px = image.load()
    return [
        (lambda i: _median([px[i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[w - 1 - i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[x, i] for x in range(0, w, 2)]), h // 4),
        (lambda i: _median([px[x, h - 1 - i] for x in range(0, w, 2)]), h // 4),
    ]


def frame(image: Image.Image, canvas: Box) -> dict:
    w, h = image.size
    depths = (canvas[0], w - canvas[2], canvas[1], h - canvas[3])
    out = {}
    for side, (line, _), depth in zip(("left", "right", "top", "bottom"), _edge_lines(image), depths, strict=True):
        out[side] = {"runs": runs([line(d) for d in range(depth)]), "canvas_at": depth}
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
    return {**along, "runs": [{**run, "from": run["from"] + start, "to": run["to"] + start} for run in runs(colours)]}


def runs(colours: list[tuple]) -> list[dict]:
    found: list[dict] = []
    for i, colour in enumerate(colours):
        if found and not _far(colour, found[-1]["first"], BORDER_TOLERANCE):
            found[-1]["to"] = i + 1
            found[-1]["points"].append(colour)
        else:
            found.append({"from": i, "to": i + 1, "first": colour, "points": [colour]})
    out: list[dict] = []
    for run in found:
        short = run["to"] - run["from"] < RUN_MIN
        last = out[-1] if out else None
        if last and short and last.get("mixed"):
            last["to"] = run["to"]
        elif last and not short and "points" in last and not _far(_median(run["points"]), _median(last["points"]), BORDER_TOLERANCE):
            last["to"] = run["to"]
            last["points"] += run["points"]
        elif short:
            out.append({"from": run["from"], "to": run["to"], "mixed": True})
        else:
            out.append({"from": run["from"], "to": run["to"], "points": run["points"]})
    return [{"from": r["from"], "to": r["to"], **({"mixed": True} if r.get("mixed") else {"colour": hex_colour(_median(r["points"]))})} for r in out]


def region(image: Image.Image, back: Image.Image | None, box: Box) -> dict:
    px = image.load()
    bp = back.load() if back is not None else None
    x0, y0, x1, y1 = box
    points = [(x, y) for y in range(y0, y1, 2) for x in range(x0, x1, 2)]
    buckets: dict[tuple, list] = {}
    for x, y in points:
        buckets.setdefault(tuple(c // QUANTUM for c in px[x, y]), []).append(px[x, y])
    top = sorted(buckets.values(), key=len, reverse=True)[:3]
    colours = [{"colour": hex_colour(_median(group)), "share": round(len(group) / len(points), 3)} for group in top]
    base = sum(_median(top[0])) / 3 if top else 0
    ink = sum(_text(px[x, y], base) for x, y in points) / len(points)
    out = {"box": list(box), "width": x1 - x0, "height": y1 - y0, "colours": colours, "ink_share": round(ink, 3), "text_height": text_height(image, box)}
    if bp is not None:
        out["content_share"] = round(sum(_far(px[x, y], bp[x, y], CONTENT_TOLERANCE) for x, y in points) / len(points), 3)
    return out


def look(image: Image.Image, box: Box) -> Image.Image:
    crop = image.crop(box)
    scale = LOOK_SCALE if max(crop.size) < LOOK_MIN else 1
    return crop.resize((crop.size[0] * scale, crop.size[1] * scale)) if scale > 1 else crop
