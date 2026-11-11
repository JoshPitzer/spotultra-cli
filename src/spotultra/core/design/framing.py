import json
import math
import statistics
from functools import cache
from itertools import pairwise, product
from pathlib import Path

from PIL import Image, ImageOps

from ...errors import ProjectError
from .constants import (
    BORDER_TOLERANCE,
    CANVAS_EDGES,
    CANVAS_GAP_SHARE,
    CANVAS_LEVEL,
    CANVAS_MIN_SHARE,
    CANVAS_TOLERANCE,
    CENTRE,
    CONTENT_GAP_SHARE,
    CONTENT_LEVEL,
    CONTENT_TOLERANCE,
    CONTROL_PAD,
    DIAGONAL,
    FRAME_TOLERANCE,
    INK,
    MARGIN,
    RING_RATIO,
    RUN_MIN,
    SMALL_TEXT,
    Box,
)
from .geometry import _outer
from .shades import _far, _median, _share, _white, canvas_colour, hex_colour, line_shares, near_mask, tone


def load(path: Path) -> Image.Image:
    if not path.is_file():
        raise ProjectError(f"{path}: the stored image is missing; share it again with `spotultra example --file <image>`")
    try:
        with Image.open(path) as source:
            encoded_size, encoded_mode = list(source.size), source.mode
            exif = source.getexif()
            orientation = exif.get(274)
            if orientation is not None and type(orientation) is not int:
                del exif[274]
                source.info["exif"] = exif.tobytes()
                orientation = None
            upright = ImageOps.exif_transpose(source)
            has_alpha = "A" in upright.getbands() or "transparency" in upright.info
            composited = False
            alpha_corners = None
            if has_alpha:
                rgba = upright.convert("RGBA")
                composited = rgba.getchannel("A").getextrema()[0] < 255
                alpha_corners = _alpha_corners(rgba.getchannel("A")) if composited else None
                image = Image.alpha_composite(Image.new("RGBA", upright.size, (255, 255, 255, 255)), rgba).convert("RGB") if composited else rgba.convert("RGB")
                image.info.update(upright.info)
                image.info.pop("transparency", None)
            else:
                image = upright.convert("RGB")
            image.info["input_normalization"] = {
                "encoded_size": encoded_size,
                "encoded_mode": encoded_mode,
                "exif_orientation": orientation,
                "orientation_applied": orientation in range(2, 9) if orientation is not None else False,
                "alpha_composited": composited,
                "alpha_matte": "#FFFFFF" if composited else None,
                "alpha_corners": alpha_corners,
            }
            return image
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: not an image Pillow can read: {e}") from None


def _alpha_corners(alpha: Image.Image) -> dict[str, int]:
    w, h = alpha.size
    px = alpha.load()
    starts = {"top_left": (0, 0, 1, 1), "top_right": (w - 1, 0, -1, 1), "bottom_left": (0, h - 1, 1, -1), "bottom_right": (w - 1, h - 1, -1, -1)}
    out = {}
    limit = max(1, min(w, h) // 2 + 1)
    for name, (x0, y0, sx, sy) in starts.items():
        across = next((d for d in range(limit) if px[x0 + d * sx, y0]), limit)
        down = next((d for d in range(limit) if px[x0, y0 + d * sy]), limit)
        out[name] = max(across, down) if across and down else 0
    return out


def parse_box(text: str, size: tuple[int, int]) -> Box:
    parts = [p.strip() for p in text.split(",")]
    if len(parts) != 4 or not all(p.lstrip("-").isdigit() for p in parts):
        raise ProjectError(f"--box {text!r}: four whole numbers, left,top,right,bottom in pixels of the image")
    left, top, right, bottom = (int(p) for p in parts)
    if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        raise ProjectError(f"--box {text!r}: must lie within the image ({size[0]} x {size[1]}) with left < right and top < bottom")
    return left, top, right, bottom


def parse_regions(text: str, size: tuple[int, int], option: str = "--regions") -> list[Box]:
    try:
        regions = json.loads(text)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"{option} must be a JSON array of pixel boxes: {error}") from None
    if not isinstance(regions, list):
        raise ProjectError(f"{option} must be a JSON array of pixel boxes")
    found = []
    for index, region in enumerate(regions):
        if not isinstance(region, list) or len(region) != 4 or any(type(value) is not int for value in region):
            raise ProjectError(f"{option} entry {index + 1} needs four whole pixel coordinates")
        box = parse_box(",".join(map(str, region)), size)
        if box not in found:
            found.append(box)
    return found


def canvas_box(image: Image.Image, diagnostics: dict | None = None) -> Box:
    return canvas_choice(image, diagnostics)[0]


def canvas_choice(image: Image.Image, diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]]:
    w, h = image.size
    colour = canvas_colour(image, (0, 0, w, h))
    dominant = colour
    framed = framed_box(image, colour, diagnostics)
    if framed:
        return framed
    if _white(colour):
        candidate = tone(image, (0, 0, w, h))
        box = _canvas_bounds(image, candidate)
        left, top, right, bottom = box
        edges = (
            (left, top, min(left + MARGIN, right), bottom),
            (max(left, right - MARGIN), top, right, bottom),
            (left, top, right, min(top + MARGIN, bottom)),
            (left, max(top, bottom - MARGIN), right, bottom),
        )
        if sum(_share(image, edge, candidate, CANVAS_TOLERANCE) > CANVAS_MIN_SHARE for edge in edges) < CANVAS_EDGES:
            white_box, content = _canvas_bounds(image, colour), content_box(image)
            box = (min(white_box[0], content[0]), min(white_box[1], content[1]), max(white_box[2], content[2]), max(white_box[3], content[3]))
        else:
            colour = candidate
    else:
        box = _canvas_bounds(image, colour)
    if box != (0, 0, w, h) and ((box[2] - box[0]) * (box[3] - box[1]) < CANVAS_MIN_SHARE * w * h or not _canvas_surround(image, box)):
        return (0, 0, w, h), dominant
    return box, colour


def _canvas_surround(image: Image.Image, box: Box) -> bool:
    w, h = image.size
    left, top, right, bottom = box
    if not (left and top and right < w and bottom < h):
        return False
    px = image.load()
    exterior = _median([px[x, y] for x in range(w) for y in (0, h - 1)] + [px[x, y] for y in range(h) for x in (0, w - 1)])
    chrome_end = 0
    if _far(px[0, 0], exterior, FRAME_TOLERANCE):
        chrome = px[0, 0]
        while chrome_end < top and _far(px[0, chrome_end], exterior, FRAME_TOLERANCE):
            if any(_far(px[x, chrome_end], chrome, FRAME_TOLERANCE) for x in range(w)):
                chrome_end = 0
                break
            chrome_end += 1
        if chrome_end and top - chrome_end < RUN_MIN:
            return False
    outside = ((0, chrome_end, w, top), (0, bottom, w, h), (0, top, left, bottom), (right, top, w, bottom))
    if all(not _far(px[x, y], exterior, FRAME_TOLERANCE) for x0, y0, x1, y1 in outside for y in range(y0, y1) for x in range(x0, x1)):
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
    if all(not _far(pixel, exterior, FRAME_TOLERANCE) for pixel in line):
        return True
    darkest = 0
    previous = None
    for pixel in line:
        attenuation = [outside - current for outside, current in zip(exterior, pixel, strict=True)]
        if min(attenuation) < -BORDER_TOLERANCE or max(attenuation) - min(attenuation) > FRAME_TOLERANCE:
            return False
        depth = statistics.mean(attenuation)
        if depth + BORDER_TOLERANCE < darkest or (previous is not None and _far(pixel, previous, CONTENT_TOLERANCE)):
            return False
        darkest = max(darkest, depth)
        previous = pixel
    return True


def _canvas_bounds(image: Image.Image, colour: tuple[int, int, int]) -> Box:
    w, h = image.size
    if min(w, h) == 1:
        return 0, 0, w, h
    near = near_mask(image, colour, CANVAS_TOLERANCE)
    box = (int(w * CENTRE), int(h * CENTRE), int(w * (1 - CENTRE)), int(h * (1 - CENTRE)))
    for _ in range(2):
        rows = line_shares(near.crop((box[0], 0, box[2], h)), True)
        cols = line_shares(near.crop((0, box[1], w, box[3])), False)
        top, bottom = _outer(rows, CANVAS_LEVEL, int(h * CANVAS_GAP_SHARE))
        left, right = _outer(cols, CANVAS_LEVEL, int(w * CANVAS_GAP_SHARE))
        box = (left, top, right + 1, bottom + 1)
    return box


def content_box(image: Image.Image) -> Box:
    w, h = image.size
    px = image.load()
    border = [px[x, 0] for x in range(w)] + [px[x, h - 1] for x in range(w)] + [px[0, y] for y in range(h)] + [px[w - 1, y] for y in range(h)]
    frame = _median(border)
    far = near_mask(image, frame, FRAME_TOLERANCE).point(lambda value: 255 - value)
    rows = line_shares(far, True)
    cols = line_shares(far, False)
    top, bottom = _outer(rows, CONTENT_LEVEL, int(h * CONTENT_GAP_SHARE))
    left, right = _outer(cols, CONTENT_LEVEL, int(w * CONTENT_GAP_SHARE))
    return left, top, right + 1, bottom + 1


UNCORROBORATED_EXTERIOR = "uncorroborated_exterior"
INCONSISTENT_PERIMETER = "inconsistent_perimeter"


def framed_box(image: Image.Image, colour: tuple[int, int, int], diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]] | None:
    found = _perimeter_frame(image, diagnostics)
    if found:
        if diagnostics is not None:
            diagnostics["method"] = "perimeter"
        return found
    return _tone_frame(image, colour, diagnostics)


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
            if not _canvas_surround(image, (outer_left, outer_top, w - outer_right, h - outer_bottom)):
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


def _tone_frame(image: Image.Image, colour: tuple[int, int, int], diagnostics: dict | None = None) -> tuple[Box, tuple[int, int, int]] | None:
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
    if not _canvas_surround(image, support):
        if diagnostics is not None:
            diagnostics["rejection"] = UNCORROBORATED_EXTERIOR
        return None
    if diagnostics is not None:
        diagnostics.update(accepted=True, box=list(box))
    return box, _median(inside)


def validate_radius(radius: int, size: tuple[int, int]) -> int:
    if type(radius) is not int or not 0 <= radius <= min(size) // 2:
        raise ProjectError(f"--radius must be a whole number from 0 to {min(size) // 2} for this canvas")
    return radius


def rounded_canvas(image: Image.Image, box: Box, radius: int) -> tuple[Image.Image, dict]:
    width, height = box[2] - box[0], box[3] - box[1]
    validate_radius(radius, (width, height))
    canvas = crop(image, box).convert("RGB")
    px = canvas.load()
    starts = {
        "top_left": (0, 0, 1, 1),
        "top_right": (width - 1, 0, -1, 1),
        "bottom_left": (0, height - 1, 1, -1),
        "bottom_right": (width - 1, height - 1, -1, -1),
    }
    metadata = {
        "explicit_frame": True,
        "chosen": True,
        "radius": radius,
        "corners": dict.fromkeys(starts, radius),
        "matte": "#FFFFFF",
        "removed_pixels": 0,
        "regions": [],
        "sample_excludes": [],
        "uncertain": [],
    }
    for name, (x0, y0, sx, sy) in starts.items():
        masked, changed = [], 0
        for v in range(radius):
            inset = max(0, math.ceil(radius - (radius**2 - (radius - v - 0.5) ** 2) ** 0.5 - 0.5))
            for u in range(inset):
                point = (x0 + u * sx, y0 + v * sy)
                changed += px[point] != (255, 255, 255)
                px[point] = (255, 255, 255)
                masked.append(point)
        if masked:
            bounds = [min(x for x, _ in masked), min(y for _, y in masked), max(x for x, _ in masked) + 1, max(y for _, y in masked) + 1]
            metadata["regions"].append({"corner": name, "box": bounds, "removed_pixels": changed})
            metadata["sample_excludes"].append(bounds)
            metadata["removed_pixels"] += changed
    return canvas, metadata


def clean_frame_corners(image: Image.Image, box: Box, finding: dict | None = None) -> tuple[Image.Image, dict]:
    canvas = crop(image, box).convert("RGB")
    radius = corners(canvas)
    metadata = {
        "explicit_frame": False,
        "source_corners": radius,
        "corners": dict(radius),
        "matte": "#FFFFFF",
        "removed_pixels": 0,
        "regions": [],
        "sample_excludes": [],
        "corner_evidence": {},
        "uncertain": [],
    }
    if finding is None:
        finding = {}
        framed_box(image, canvas_colour(image, (0, 0, *image.size)), finding)
    if not finding.get("accepted") or list(finding.get("box", [])) != list(box):
        return canvas, metadata
    metadata["explicit_frame"] = True
    thickness = max(side["inner_depth"] - side["outer_depth"] for side in finding["sides"].values())
    outer = (
        finding["sides"]["left"]["outer_depth"],
        finding["sides"]["top"]["outer_depth"],
        image.width - finding["sides"]["right"]["outer_depth"],
        image.height - finding["sides"]["bottom"]["outer_depth"],
    )
    outer_corners = corners(crop(image, outer))
    metadata["outer_box"] = list(outer)
    metadata["outer_corners"] = outer_corners
    raw = image.load()
    width, height = canvas.size
    px = canvas.load()
    starts = {
        "top_left": (0, 0, 1, 1),
        "top_right": (width - 1, 0, -1, 1),
        "bottom_left": (0, height - 1, 1, -1),
        "bottom_right": (width - 1, height - 1, -1, -1),
    }
    proposed = []
    for name, (x0, y0, sx, sy) in starts.items():
        adjoining = ("left" if sx > 0 else "right", "top" if sy > 0 else "bottom")
        palette = [tuple(bytes.fromhex(finding["sides"][side]["ring_colour"][1:])) for side in adjoining]
        exterior = [tuple(bytes.fromhex(finding["sides"][side]["exterior_colour"][1:])) for side in adjoining]
        limit = max(1, min(width, height) // 2)
        measured = max(radius[name], outer_corners[name])
        reach = min(limit, (measured or math.ceil(limit * DIAGONAL)) + 2 * thickness)
        points = {(u, v) for v in range(reach) for u in range(reach) if _frame_pixel(px[x0 + u * sx, y0 + v * sy], palette)}
        islands = []
        edge_islands = []
        while points:
            start = points.pop()
            island = {start}
            stack = [start]
            while stack:
                u, v = stack.pop()
                for other in ((u + du, v + dv) for du in (-1, 0, 1) for dv in (-1, 0, 1) if du or dv):
                    if other in points:
                        points.remove(other)
                        island.add(other)
                        stack.append(other)
            touches_x = any(u == 0 for u, _ in island)
            touches_y = any(v == 0 for _, v in island)
            if touches_x or touches_y:
                edge_islands.append(island)
            if touches_x and touches_y:
                islands.append(island)
        if edge_islands:
            edge_points = {point for island in edge_islands for point in island}
            actual_edge = [(x0 + u * sx, y0 + v * sy) for u, v in edge_points]
            padding = MARGIN if any(max(u, v) == reach - 1 for u, v in edge_points) else CONTROL_PAD
            metadata["sample_excludes"].append(
                [
                    max(0, min(x for x, _ in actual_edge) - padding),
                    max(0, min(y for _, y in actual_edge) - padding),
                    min(width, max(x for x, _ in actual_edge) + padding + 1),
                    min(height, max(y for _, y in actual_edge) + padding + 1),
                ]
            )
        if not islands:
            continue
        outer_point = (outer[0] if sx > 0 else outer[2] - 1, outer[1] if sy > 0 else outer[3] - 1)
        outside = any(not _far(raw[outer_point], colour, FRAME_TOLERANCE) for colour in exterior)
        outer_supported = outside and all(_far(raw[outer_point], colour, CONTENT_TOLERANCE) for colour in palette)
        if len(islands) != 1:
            metadata["uncertain"].append({"corner": name, "reason": "corner_geometry_unresolved"})
            continue
        island = islands[0]
        extent = max(max(u for u, _ in island), max(v for _, v in island))
        horizontal = [-1] * (max(v for _, v in island) + 1)
        vertical = [-1] * (max(u for u, _ in island) + 1)
        for u, v in island:
            horizontal[v] = max(horizontal[v], u)
            vertical[u] = max(vertical[u], v)
        arc = _corner_arc(horizontal, vertical)
        inside = [tuple(bytes.fromhex(finding["sides"][side]["inside_colour"][1:])) for side in adjoining]
        surface = _corner_surface(px, x0, y0, sx, sy, reach, inside)
        metadata["corner_evidence"][name] = {
            "accepted": False,
            "outer_supported": outer_supported,
            "palette_envelope": arc,
            "inner_surface": {key: value for key, value in surface.items() if key not in ("horizontal", "vertical")},
        }
        curved = all(
            sum(after < before for before, after in pairwise(profile)) >= 2 and len({before - after for before, after in pairwise(profile)}) > 1
            for profile in (horizontal, vertical)
        )
        palette_shape = (
            curved
            and max(len(horizontal), len(vertical)) <= RING_RATIO * min(len(horizontal), len(vertical))
            and not (outer_corners[name] and extent > outer_corners[name] + CONTROL_PAD)
            and not any(value > min(profile[: index + 1]) + CONTROL_PAD for profile in (horizontal, vertical) for index, value in enumerate(profile))
        )
        outside_surface = surface["supported"] and all(
            v < len(surface["horizontal"]) and u < surface["horizontal"][v] and u < len(surface["vertical"]) and v < surface["vertical"][u] for u, v in island
        )
        if (
            extent >= reach - 1
            or not (palette_shape or outside_surface)
            or (surface["supported"] and not outside_surface)
            or surface.get("reason") == "inner_frontier_nonconvex"
            or (surface.get("reason") == "inner_frontier_curvature_unresolved" and extent > 2 * CONTROL_PAD + 1)
        ):
            metadata["uncertain"].append({"corner": name, "reason": "frame_connected_content"})
            continue
        actual = [(x0 + u * sx, y0 + v * sy) for u, v in island]
        proposed.append(
            {
                "corner": name,
                "actual": actual,
                "extent": extent,
                "outer_supported": outer_supported,
                "surface": surface,
                "outside_surface": outside_surface,
            }
        )
    for candidate in proposed:
        name, actual, extent = candidate["corner"], candidate["actual"], candidate["extent"]
        peers = [
            other["corner"]
            for other in proposed
            if other["corner"] != name and other["outside_surface"] and max(extent, other["extent"]) <= RING_RATIO * max(1, min(extent, other["extent"]))
        ]
        corroborated = candidate["outside_surface"] and bool(peers)
        if not candidate["outer_supported"] and not corroborated:
            metadata["uncertain"].append({"corner": name, "reason": "outer_corner_geometry_unresolved"})
            continue
        metadata["corner_evidence"][name].update(
            accepted=True,
            proof="outer_corner" if candidate["outer_supported"] else "corroborated_inner_surface",
            corroborating_corners=peers if corroborated else [],
        )
        for point in actual:
            px[point] = (255, 255, 255)
        metadata["removed_pixels"] += len(actual)
        surface_radius = (
            max(
                candidate["surface"]["horizontal"][0],
                candidate["surface"]["vertical"][0],
                len(candidate["surface"]["horizontal"]) - 1,
                len(candidate["surface"]["vertical"]) - 1,
            )
            if candidate["surface"]["supported"]
            else 0
        )
        metadata["corners"][name] = max(radius[name], extent + 1, surface_radius)
        metadata["regions"].append(
            {
                "corner": name,
                "box": [min(x for x, _ in actual), min(y for _, y in actual), max(x for x, _ in actual) + 1, max(y for _, y in actual) + 1],
                "removed_pixels": len(actual),
            }
        )
    return canvas, metadata


def _corner_surface(px, x0: int, y0: int, sx: int, sy: int, reach: int, colours: list[tuple]) -> dict:
    unsupported = {"supported": False}
    if _far(colours[0], colours[1], CONTENT_TOLERANCE):
        return {**unsupported, "reason": "inner_surfaces_differ"}
    colour = _median(colours)
    surface = {(u, v) for v in range(reach) for u in range(reach) if not _far(px[x0 + u * sx, y0 + v * sy], colour, CONTENT_TOLERANCE)}
    connected = {(u, v) for u, v in surface if u == reach - 1 or v == reach - 1}
    stack = list(connected)
    while stack:
        u, v = stack.pop()
        for other in ((u - 1, v), (u + 1, v), (u, v - 1), (u, v + 1)):
            if other in surface and other not in connected:
                connected.add(other)
                stack.append(other)
    if len(connected) < CANVAS_MIN_SHARE * reach * reach:
        return {**unsupported, "reason": "insufficient_inner_surface"}
    minima = [[reach] * reach, [reach] * reach]
    for u, v in connected:
        minima[0][v] = min(minima[0][v], u)
        minima[1][u] = min(minima[1][u], v)
    profiles = []
    proof = []
    for frontier in minima:
        profile = []
        for first in frontier:
            if first == reach:
                return {**unsupported, "reason": "inner_surface_incomplete"}
            profile.append(first)
            if not first:
                break
        if len(profile) < SMALL_TEXT or profile[-1] or profile[0] < SMALL_TEXT:
            return {**unsupported, "reason": "no_bounded_inner_frontier"}
        bows = [profile[0] * (1 - index / (len(profile) - 1)) - value for index, value in enumerate(profile)]
        middle = bows[len(profile) // 4 : 3 * len(profile) // 4 + 1]
        monotone = not any(value > min(profile[: index + 1]) + CONTROL_PAD for index, value in enumerate(profile))
        proof.append({"extent": len(profile), "first": profile[0], "median_bow": round(statistics.median(middle), 3), "minimum_bow": round(min(bows), 3)})
        profiles.append(profile)
        if not monotone or min(bows) < -CONTROL_PAD:
            return {**unsupported, "reason": "inner_frontier_nonconvex", "frontiers": proof}
        if statistics.median(middle) < CONTROL_PAD:
            return {**unsupported, "reason": "inner_frontier_curvature_unresolved", "frontiers": proof}
    return {"supported": True, "frontiers": proof, "horizontal": profiles[0], "vertical": profiles[1]}


def _corner_arc(horizontal: list[int], vertical: list[int]) -> dict:
    arc_error, line_error, count = 0.0, 0.0, 0
    scale = min(len(horizontal), len(vertical))
    for profile in (horizontal, vertical):
        width = profile[0] + 1
        for fraction in (CENTRE, 0.5, 1 - CENTRE):
            index = min(len(profile) - 1, round(fraction * (len(profile) - 1)))
            at = (index + 0.5) / len(profile)
            actual = (profile[index] + 0.5) / width
            arc_error += abs(actual - (1 - (1 - (1 - at) ** 2) ** 0.5))
            line_error += abs(actual - (1 - at))
            count += 1
    arc_error, line_error = arc_error / count, line_error / count
    return {"supported": arc_error + CONTROL_PAD / scale < line_error, "arc_error": round(arc_error, 4), "line_error": round(line_error, 4)}


def _frame_pixel(pixel: tuple[int, int, int], palette: list[tuple]) -> bool:
    return any(
        not _far(pixel, colour, CONTENT_TOLERANCE)
        or (max(colour) <= INK and sum(pixel) <= sum(colour) and max(pixel) - min(pixel) <= max(colour) - min(colour) + 2 * FRAME_TOLERANCE)
        for colour in palette
    )


def crop(image: Image.Image, box: Box) -> Image.Image:
    return image.crop(box)


def corners(canvas: Image.Image) -> dict[str, int]:
    w, h = canvas.size
    px = canvas.load()
    starts = {"top_left": (0, 0, 1, 1), "top_right": (w - 1, 0, -1, 1), "bottom_left": (0, h - 1, 1, -1), "bottom_right": (w - 1, h - 1, -1, -1)}
    out = {}
    for name, (x0, y0, sx, sy) in starts.items():
        base = px[x0, y0]
        edge_reach = max(1, min(w, h) // 2 + 1)
        reach = max(1, math.ceil((edge_reach - 1) * DIAGONAL) + 1)
        across = next((d for d in range(1, edge_reach) if _far(px[x0 + d * sx, y0], base, BORDER_TOLERANCE)), None)
        down = next((d for d in range(1, edge_reach) if _far(px[x0, y0 + d * sy], base, BORDER_TOLERANCE)), None)
        if across is None or down is None or max(across, down) > RING_RATIO * min(across, down):
            out[name] = 0
            continue
        own = (
            _median([px[x0 + d * sx, y0] for d in range(across, min(across + MARGIN, w))]),
            _median([px[x0, y0 + d * sy] for d in range(down, min(down + MARGIN, h))]),
        )
        depth = next((d for d in range(1, reach) if any(not _far(px[x0 + d * sx, y0 + d * sy], c, BORDER_TOLERANCE) for c in own)), None)
        radius = round(depth / DIAGONAL) if depth is not None else 0
        out[name] = radius if radius >= max(across, down) and all(_far(base, c, BORDER_TOLERANCE) for c in own) else 0
    return out


def _inset(radius: int, at: int) -> int:
    if radius <= 0 or at >= radius:
        return 0
    return int(radius - (radius**2 - (radius - at) ** 2) ** 0.5) + 2


def _edge_lines(image: Image.Image) -> list[tuple]:
    w, h = image.size
    px = image.load()
    return [
        (lambda i: _median([px[i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[w - 1 - i, y] for y in range(0, h, 2)]), w // 4),
        (lambda i: _median([px[x, i] for x in range(0, w, 2)]), h // 4),
        (lambda i: _median([px[x, h - 1 - i] for x in range(0, w, 2)]), h // 4),
    ]
