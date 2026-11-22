import statistics
from itertools import islice

from PIL import Image

from ....errors import ProjectError
from ..constants import (
    ACROSS_SHARE,
    BAND_TOLERANCE,
    BORDER_TOLERANCE,
    GRID,
    MARGIN,
    RUN_MIN,
    constants_data,
    messages,
)
from ..framing.boxes import inset_box as _inset
from ..framing.rounding import corners
from ..geometry import _spans
from ..shades import _far, _median, canvas_colour, hex_colour, parse_colour
from . import painting as surface_painting
from . import sides as side_reading
from . import surfaces as surface_parsing


def background(
    canvas: Image.Image,
    corner_radii: dict[str, int] | None = None,
    frame_cleanup: dict | None = None,
    colour: str | None = None,
    surfaces: list[dict] | None = None,
) -> tuple[Image.Image, dict]:
    held = constants_data()
    kinds, limits, share = held["margins"]["kinds"], held["margins"]["limits"], held["precision"]["share"]
    w, h = canvas.size
    px = canvas.load()
    radius = corners(canvas) if corner_radii is None else corner_radii
    matte = (frame_cleanup or {}).get("matte")
    chosen_surfaces = _background_choices(surfaces, canvas.size)
    if colour is not None:
        rgb = parse_colour(colour)
        finding = {"kind": kinds["colour"], "colour": hex_colour(rgb), "chosen_colour": hex_colour(rgb), "bands": [], "varies_across": False, "corners": radius}
        image, finding = surface_painting.background_overlays(Image.new("RGB", canvas.size, rgb), finding, chosen_surfaces, canvas)
        return _matted(image, radius, matte), finding
    excludes = [tuple(box) for box in (frame_cleanup or {}).get("sample_excludes", [])]

    def excluded(x: int, y: int) -> bool:
        return any(left <= x < right and top <= y < bottom for left, top, right, bottom in excludes)

    pad = limits["margin_pad"]

    def margins(y: int, start: int = 0, end: int = w) -> tuple[list, list]:
        left = min(end - 1, max(start, pad + max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))))
        right = max(left + 1, min(end, w - pad - max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))))
        if excludes:
            first = list(islice((px[x, y] for x in range(left, end) if not excluded(x, y)), MARGIN))
            last = list(islice((px[x, y] for x in range(right - 1, start - 1, -1) if not excluded(x, y)), MARGIN))
            return first, last
        return [px[x, y] for x in range(left, min(left + MARGIN, end))], [px[x, y] for x in range(max(start, right - MARGIN), right)]

    samples = [margins(y) for y in range(h)]
    native_samples = [tuple([px[x, y] for x in span if not excluded(x, y)] for span in (range(min(MARGIN, w)), range(max(0, w - MARGIN), w))) for y in range(h)]
    surfaces = side_reading.background_sides(canvas, native_samples, excluded)
    left = max((surface["box"][2] for surface in surfaces if surface["box"][0] == 0), default=0)
    right = min((surface["box"][0] for surface in surfaces if surface["box"][2] == w), default=w)
    if surfaces:
        samples = [margins(y, left, right) for y in range(h)]
    unknown = [not first or not last for first, last in samples]
    edge_colours = [_median(side) for pair in samples for side in pair if side]
    base_colour = side_reading.background_mode(edge_colours) if edge_colours else canvas_colour(canvas, (0, 0, w, h))
    rows = []
    for y, (first, last) in enumerate(samples):
        candidates = [_median(side) for side in (first, last) if side]
        if len(candidates) == 2 and _far(*candidates, BORDER_TOLERANCE):
            supported = [candidate for candidate in candidates if not _far(candidate, base_colour, BORDER_TOLERANCE)]
            if supported:
                rows.append(supported[0])
            else:
                points = [px[x, y] for x in range(left, right, GRID) if not excluded(x, y)]
                rows.append(max(candidates, key=lambda candidate: sum(not _far(point, candidate, BORDER_TOLERANCE) for point in points)))
        elif candidates:
            rows.append(_median(candidates))
        else:
            rows.append(base_colour)
    smooth = []
    reach = limits["smoothing_reach"]
    for y in range(h):
        values = [rows[at] for at in range(max(0, y - reach), min(h, y + reach + 1)) if not unknown[at]]
        smooth.append(_median(values) if values else rows[y])
    sides = []
    disagreeing = []
    for y in range(h):
        first, last = samples[y]
        if first and last:
            differs = _far(_median(first), _median(last), BAND_TOLERANCE)
            disagreeing.append(differs)
            if y % limits["across_stride"] == 0:
                sides.append(differs)
        else:
            disagreeing.append(False)
    light = [sum(c) / 3 for c in smooth]
    trusted = [colour for colour, uncertain in zip(smooth, unknown, strict=True) if not uncertain]
    base = statistics.median(sum(colour) / 3 for colour in trusted or smooth)
    colour = _median(trusted or smooth)
    bands = []
    for start, end in _spans([not unknown[y] and abs(v - base) > BAND_TOLERANCE for y, v in enumerate(light)], 1):
        bands.append({"from": round(start / h, share), "to": round((end + 1) / h, share), "colour": hex_colour(_median(smooth[start : end + 1]))})
    varies_across = bool(surfaces) or sum(sides) / max(len(sides), 1) > ACROSS_SHARE
    out = Image.new("RGB", (w, h))
    for y in range(h):
        out.paste(smooth[y], (0, y, w, y + 1))
    for surface in surfaces:
        out.paste(tuple(bytes.fromhex(surface["colour"][1:])), tuple(surface["box"]))
        for y, (first, last) in enumerate(native_samples):
            if first and last and not _far(_median(first), _median(last), BORDER_TOLERANCE) and not _far(_median(first), smooth[y], BORDER_TOLERANCE):
                out.paste(smooth[y], (surface["box"][0], y, surface["box"][2], y + 1))
    kind = kinds["image"] if bands or varies_across or any(unknown) else kinds["colour"]
    finding = {"kind": kind, "colour": hex_colour(colour), "bands": bands, "varies_across": varies_across, "corners": radius}
    finding["side_disagreement"] = [
        {
            "rows": [start, end + 1],
            "left": hex_colour(_median([_median(samples[y][0]) for y in range(start, end + 1) if samples[y][0]])),
            "right": hex_colour(_median([_median(samples[y][1]) for y in range(start, end + 1) if samples[y][1]])),
        }
        for start, end in _spans(disagreeing, RUN_MIN)
        if end - start + 1 >= RUN_MIN
    ]
    if surfaces:
        finding["side_surfaces"] = surfaces
    if excludes:
        finding["sample_excludes"] = [list(box) for box in excludes]
        finding["sampling_uncertainty"] = [
            {"rows": [start, end + 1], "reason": held["margins"]["reasons"]["insufficient_unmasked_margin_samples"]} for start, end in _spans(unknown, 1)
        ]
    image, finding = surface_painting.background_overlays(out, finding, chosen_surfaces, canvas)
    return _matted(image, radius, matte), finding


def _matted(image: Image.Image, radius: dict[str, int], matte: str | None) -> Image.Image:
    if not matte or not any(radius.values()):
        return image
    colour = parse_colour(matte)
    w, h = image.size
    px = image.load()
    for y in range(h):
        left = max(_inset(radius["top_left"], y), _inset(radius["bottom_left"], h - 1 - y))
        right = max(_inset(radius["top_right"], y), _inset(radius["bottom_right"], h - 1 - y))
        for x in range(min(left, w)):
            px[x, y] = colour
        for x in range(max(0, w - right), w):
            px[x, y] = colour
    return image


def _background_choices(surfaces: list[dict] | None, size: tuple[int, int]) -> list[dict]:
    if surfaces is None:
        return []
    if not isinstance(surfaces, list):
        raise ProjectError(messages()["background"]["surfaces"])
    return [surface_parsing.surface_choice(surface, size) for surface in surfaces]
