from functools import cache
from itertools import product

from PIL import Image

from ..constants import (
    CANVAS_MIN_SHARE,
    CONTENT_TOLERANCE,
    FRAME_TOLERANCE,
    MARGIN,
    RING_RATIO,
    RUN_MIN,
    Box,
)
from ..shades import _far, _median, canvas_colour, hex_colour, tone
from . import surround as surrounding

UNCORROBORATED_EXTERIOR = "uncorroborated_exterior"
INCONSISTENT_PERIMETER = "inconsistent_perimeter"


def framed_box(image: Image.Image, colour: tuple[int, int, int], diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]] | None:
    found = _perimeter_frame(image, diagnostics)
    if found:
        if diagnostics is not None:
            diagnostics["method"] = "perimeter"
        return found
    return tone_frame(image, colour, diagnostics)


def _perimeter_frame(image: Image.Image, diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]] | None:
    w, h = image.size
    sides = ("left", "right", "top", "bottom")
    candidates = [_frame_transitions(cache(line), limit) for line, limit in _edge_lines(image)]
    details = {"accepted": False, "candidate_counts": dict(zip(sides, map(len, candidates), strict=True))}
    for seed in candidates[0]:
        choices = [[seed]]
        width = seed["inner_depth"] - seed["outer_depth"]
        for findings in candidates[1:]:
            choices.append(
                [
                    finding
                    for finding in findings
                    if not _far(finding["ring"], seed["ring"], 2 * FRAME_TOLERANCE)
                    and max(width, finding["inner_depth"] - finding["outer_depth"]) <= RING_RATIO * min(width, finding["inner_depth"] - finding["outer_depth"])
                ]
            )
        for selected in product(*choices):
            rings = [finding["ring"] for finding in selected]
            thickness = [finding["inner_depth"] - finding["outer_depth"] for finding in selected]
            if any(_far(ring, _median(rings), CONTENT_TOLERANCE) for ring in rings) or max(thickness) > RING_RATIO * min(thickness):
                continue
            left, right, top, bottom = [finding["inner_depth"] for finding in selected]
            box = (left, top, w - right, h - bottom)
            if (box[2] - box[0]) * (box[3] - box[1]) < CANVAS_MIN_SHARE * w * h:
                continue
            outer_left, outer_right, outer_top, outer_bottom = [finding["outer_depth"] for finding in selected]
            if not surrounding.canvas_surround(image, (outer_left, outer_top, w - outer_right, h - outer_bottom)):
                continue
            if diagnostics is not None:
                diagnostics.update(details, accepted=True, box=list(box), sides=dict(zip(sides, map(_frame_finding, selected), strict=True)))
            return box, _median([finding["inside"] for finding in selected])
    if diagnostics is not None:
        diagnostics.update(
            details,
            rejection="no_coherent_perimeter",
            sides={side: [_frame_finding(finding) for finding in found[:MARGIN]] for side, found in zip(sides, candidates, strict=True)},
        )
    return None


def _frame_transitions(line, limit: int) -> list[dict]:
    cursor = 0
    found = []
    while cursor < limit - RUN_MIN:
        exterior = line(cursor)
        outer = next((d for d in range(cursor + 1, limit) if _far(line(d), exterior, CONTENT_TOLERANCE)), None)
        if outer is None:
            break
        peaks = [(d, line(d)) for d in range(outer, min(outer + MARGIN, limit))]
        peak, ring = max(peaks, key=lambda point: max(abs(a - b) for a, b in zip(point[1], exterior, strict=True)))
        inner = next(
            (
                d
                for d in range(peak + 1, limit - RUN_MIN + 1)
                if all(_far(line(at), ring, FRAME_TOLERANCE) and not _far(line(at), line(d), FRAME_TOLERANCE) for at in range(d, d + RUN_MIN))
            ),
            None,
        )
        if inner is None:
            break
        if _far(ring, line(inner), CONTENT_TOLERANCE):
            found.append({"exterior": exterior, "outer_depth": outer, "ring": ring, "ring_depth": peak, "inner_depth": inner, "inside": line(inner)})
        cursor = peak
    return found


def _frame_finding(finding: dict) -> dict:
    return {
        "exterior_colour": hex_colour(finding["exterior"]),
        "outer_depth": finding["outer_depth"],
        "ring_colour": hex_colour(finding["ring"]),
        "ring_depth": finding["ring_depth"],
        "inner_depth": finding["inner_depth"],
        "inside_colour": hex_colour(finding["inside"]),
    }


def tone_frame(image: Image.Image, colour: tuple[int, int, int], diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]] | None:
    w, h = image.size
    own = (colour, tone(image, (0, 0, w, h)))

    def foreign(p: tuple) -> bool:
        return all(_far(p, c, CONTENT_TOLERANCE) for c in own)

    edges, thickness, inside = [], [], []
    details = {"accepted": False, "method": "tone", "sides": {}}
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(details)
    for side, (line, limit) in zip(("left", "right", "top", "bottom"), _edge_lines(image), strict=True):
        line = cache(line)
        outer = next((d for d in range(limit) if foreign(line(d))), None)
        inner = next((d for d in range(outer, limit) if not foreign(line(d))), None) if outer is not None else None
        if inner is None:
            if diagnostics is not None:
                diagnostics["rejection"] = "no_inner_transition"
            return None
        ring_depth = (outer + inner) // 2
        details["sides"][side] = _frame_finding(
            {
                "exterior": line(0),
                "outer_depth": outer,
                "ring": line(ring_depth),
                "ring_depth": ring_depth,
                "inner_depth": inner,
                "inside": line(inner),
            }
        )
        edges.append(inner)
        thickness.append(inner - outer)
        inside.append(line(inner))
    left, right, top, bottom = edges
    box = (left, top, w - right, h - bottom)
    if max(thickness) > RING_RATIO * max(min(thickness), 1):
        if diagnostics is not None:
            diagnostics["rejection"] = INCONSISTENT_PERIMETER
        return None
    if (box[2] - box[0]) * (box[3] - box[1]) < CANVAS_MIN_SHARE * w * h:
        if diagnostics is not None:
            diagnostics["rejection"] = "small_interior"
        return None
    if foreign(canvas_colour(image, box)):
        if diagnostics is not None:
            diagnostics["rejection"] = "interior_not_canvas"
        return None
    outer_left, outer_right, outer_top, outer_bottom = [side["outer_depth"] for side in details["sides"].values()]
    outer = (outer_left, outer_top, w - outer_right, h - outer_bottom)
    support = box if not any((outer_left, outer_right, outer_top, outer_bottom)) else outer
    if not surrounding.canvas_surround(image, support):
        if diagnostics is not None:
            diagnostics["rejection"] = UNCORROBORATED_EXTERIOR
        return None
    if diagnostics is not None:
        diagnostics.update(accepted=True, box=list(box))
    return box, _median(inside)


def _edge_lines(image: Image.Image) -> list[tuple]:
    w, h = image.size
    px = image.load()
    return [
        (lambda i: _median([px[i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[w - 1 - i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[x, i] for x in range(0, w, 2)]), h // 4),
        (lambda i: _median([px[x, h - 1 - i] for x in range(0, w, 2)]), h // 4),
    ]
