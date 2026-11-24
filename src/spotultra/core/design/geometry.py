from itertools import pairwise

from .constants import COVERED_AREA_SHARE, MIN_SPAN_SHARE, Box


def inside(box: Box, other: Box) -> bool:
    return other[0] <= box[0] and other[1] <= box[1] and box[2] <= other[2] and box[3] <= other[3]


def _around(boxes: list[Box]) -> Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _boxes_overlap(first: Box, second: Box) -> bool:
    return first[0] < second[2] and second[0] < first[2] and first[1] < second[3] and second[1] < first[3]


def mostly_inside(box: Box, regions: list[Box]) -> bool:
    clipped = [(max(box[0], other[0]), max(box[1], other[1]), min(box[2], other[2]), min(box[3], other[3])) for other in regions]
    clipped = [other for other in clipped if other[0] < other[2] and other[1] < other[3]]
    xs = sorted({x for other in clipped for x in (other[0], other[2])})
    area = 0
    for left, right in pairwise(xs):
        intervals = sorted((other[1], other[3]) for other in clipped if other[0] < right and other[2] > left)
        end = box[1]
        for top, bottom in intervals:
            area += (right - left) * max(0, bottom - max(top, end))
            end = max(end, bottom)
    return area >= COVERED_AREA_SHARE * (box[2] - box[0]) * (box[3] - box[1])


def flag_spans(flags: list[bool], gap: int) -> list[tuple[int, int]]:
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


def outer_span(profile: list[float], level: float, gap: int) -> tuple[int, int]:
    least = int(len(profile) * MIN_SPAN_SHARE)
    spans = _merge([(a, b) for a, b in flag_spans([v > level for v in profile], 1) if b - a >= least], gap)
    if not spans:
        return 0, len(profile) - 1
    return max(spans, key=lambda span: span[1] - span[0])


def row_components(ink, within: tuple[int, int], band: tuple[int, int]) -> list[Box]:
    points = {(x, y) for y in range(*band) for x in range(*within) if ink(x, y)}
    out = []
    while points:
        seed = points.pop()
        stack = [seed]
        left = right = seed[0]
        top = bottom = seed[1]
        while stack:
            x, y = stack.pop()
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            for ny in range(y - 1, y + 2):
                for nx in range(x - 1, x + 2):
                    if (nx, ny) in points:
                        points.remove((nx, ny))
                        stack.append((nx, ny))
        out.append((left, top, right + 1, bottom + 1))
    return sorted(out, key=lambda box: (box[1], box[0]))
