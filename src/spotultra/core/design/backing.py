import math

from PIL import Image

from .constants import BACKING_GRID, BACKING_SAMPLES, BLOCK_TOLERANCE, constants_data
from .shades import colour_distance, dominant


def fit(patch: Image.Image) -> dict | None:
    image = patch.convert("RGB")
    width, height = image.size
    step = max(1, math.isqrt(max(1, width * height // BACKING_SAMPLES)))
    px = image.load()
    points = [(x, y, px[x, y]) for y in range(0, height, step) for x in range(0, width, step)]
    flat = dominant([colour for _, _, colour in points])
    near = [point for point in points if colour_distance(point[2], flat) <= BLOCK_TOLERANCE]
    settled = 2 * len(near) >= len(points)
    kept = near if settled else points
    plane = _plane(kept)
    for trimmed in (False, False) if settled else (True, True, False, False):
        ranked = sorted(points, key=lambda point: colour_distance(point[2], _at(plane, point[0], point[1])))
        if trimmed:
            kept = ranked[: max(3, len(ranked) // 2)]
        else:
            kept = [point for point in ranked if colour_distance(point[2], _at(plane, point[0], point[1])) <= BLOCK_TOLERANCE]
        if len(kept) < 3:
            return None
        plane = _plane(kept)
    if constants_data()["backing"]["kept_ratio"] * len(kept) < len(points):
        return None
    corners = [_at(plane, x, y) for y in (0, height - 1) for x in (0, width - 1)]
    varies = max(colour_distance(first, second) for first in corners for second in corners) > BLOCK_TOLERANCE
    return {"image": _image(plane, width, height), "corners": corners, "varies": varies, "colour": _at(plane, (width - 1) / 2, (height - 1) / 2)}


def _plane(points: list[tuple]) -> list[tuple[float, float, float]]:
    n = len(points)
    mean_x, mean_y = sum(point[0] for point in points) / n, sum(point[1] for point in points) / n
    xx = sum((point[0] - mean_x) ** 2 for point in points)
    yy = sum((point[1] - mean_y) ** 2 for point in points)
    xy = sum((point[0] - mean_x) * (point[1] - mean_y) for point in points)
    det = xx * yy - xy * xy
    singular = constants_data()["backing"]["singular_tolerance"]
    out = []
    for channel in range(3):
        mean = sum(point[2][channel] for point in points) / n
        xv = sum((point[0] - mean_x) * (point[2][channel] - mean) for point in points)
        yv = sum((point[1] - mean_y) * (point[2][channel] - mean) for point in points)
        if det > singular * max(1.0, xx * yy):
            across, down = (xv * yy - yv * xy) / det, (yv * xx - xv * xy) / det
        else:
            across, down = (xv / xx if xx else 0.0), (yv / yy if yy and not xx else 0.0)
        out.append((mean - across * mean_x - down * mean_y, across, down))
    return out


def _at(plane: list[tuple[float, float, float]], x: float, y: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, round(base + across * x + down * y))) for base, across, down in plane)


def _image(plane: list[tuple[float, float, float]], width: int, height: int) -> Image.Image:
    columns, rows = max(1, math.ceil(width / BACKING_GRID)), max(1, math.ceil(height / BACKING_GRID))
    small = Image.new("RGB", (columns, rows))
    small.putdata([_at(plane, (column + 0.5) * width / columns - 0.5, (row + 0.5) * height / rows - 0.5) for row in range(rows) for column in range(columns)])
    return small if (columns, rows) == (width, height) else small.resize((width, height), Image.Resampling.BILINEAR)
