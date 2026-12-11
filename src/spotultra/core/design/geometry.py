from .constants import MIN_SPAN_SHARE, Box


def inside(box: Box, other: Box) -> bool:
    return other[0] <= box[0] and other[1] <= box[1] and box[2] <= other[2] and box[3] <= other[3]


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

