import math
import statistics
from itertools import pairwise

from PIL import Image

from ..constants import (
    CANVAS_MIN_SHARE,
    CENTRE,
    CONTENT_TOLERANCE,
    CONTROL_PAD,
    DIAGONAL,
    FRAME_TOLERANCE,
    INK,
    MARGIN,
    RING_RATIO,
    SMALL_TEXT,
    Box,
    framing_data,
    records,
)
from ..shades import canvas_colour, is_far, median_colour, parse_colour
from . import boxes as box_parsing
from . import frames as frame_finding
from . import rounding


def clean_frame_corners(image: Image.Image, box: Box, finding: dict | None = None) -> tuple[Image.Image, dict]:
    names = framing_data()
    keys, side_keys, sides = names["diagnostics"], names["finding"], names["sides"]
    reasons, proofs = names["cleanup"]["reasons"], names["cleanup"]["proofs"]
    held = records()
    cleanup_keys, evidence_keys, inner_keys = held["frame_cleanup"], held["corner_evidence"], held["inner_surface"]
    region_keys, uncertain_keys = held["cleanup_region"], held["cleanup_uncertain"]
    canvas = box_parsing.crop(image, box).convert("RGB")
    radius = rounding.corners(canvas)
    metadata = {
        cleanup_keys["explicit_frame"]: False,
        cleanup_keys["source_corners"]: radius,
        cleanup_keys["corners"]: dict(radius),
        cleanup_keys["matte"]: names["matte"],
        cleanup_keys["removed_pixels"]: 0,
        cleanup_keys["regions"]: [],
        cleanup_keys["sample_excludes"]: [],
        cleanup_keys["corner_evidence"]: {},
        cleanup_keys["uncertain"]: [],
    }
    if finding is None:
        finding = {}
        frame_finding.framed_box(image, canvas_colour(image, (0, 0, *image.size)), finding)
    if not finding.get(keys["accepted"]) or list(finding.get(keys["box"], [])) != list(box):
        return canvas, metadata
    metadata[cleanup_keys["explicit_frame"]] = True
    framed, thickness, outer, outer_corners = _frame_outer(image, finding, keys, side_keys, sides, metadata, cleanup_keys)
    raw = image.load()
    width, height = canvas.size
    px = canvas.load()
    proposed = _proposed_corners(names, held, framed, thickness, outer, outer_corners, radius, raw, px, width, height, metadata)
    _clear_corners(proposed, metadata, cleanup_keys, uncertain_keys, reasons, evidence_keys, proofs, px, radius, inner_keys, region_keys)
    return canvas, metadata


def _surface_radius(candidate, inner_keys) -> int:
    surface_radius = (
        max(
            candidate["surface"]["horizontal"][0],
            candidate["surface"]["vertical"][0],
            len(candidate["surface"]["horizontal"]) - 1,
            len(candidate["surface"]["vertical"]) - 1,
        )
        if candidate["surface"][inner_keys["supported"]]
        else 0
    )
    return surface_radius


def _clear_corners(proposed, metadata, cleanup_keys, uncertain_keys, reasons, evidence_keys, proofs, px, radius, inner_keys, region_keys) -> None:
    matte = parse_colour(metadata[cleanup_keys["matte"]])
    for candidate in proposed:
        name, actual, extent = candidate["corner"], candidate["actual"], candidate["extent"]
        peers = [
            other["corner"]
            for other in proposed
            if other["corner"] != name and other["outside_surface"] and max(extent, other["extent"]) <= RING_RATIO * max(1, min(extent, other["extent"]))
        ]
        corroborated = candidate["outside_surface"] and bool(peers)
        if not candidate["outer_supported"] and not corroborated:
            metadata[cleanup_keys["uncertain"]].append({uncertain_keys["corner"]: name, uncertain_keys["reason"]: reasons["outer_corner_geometry_unresolved"]})
            continue
        metadata[cleanup_keys["corner_evidence"]][name].update(
            {
                evidence_keys["accepted"]: True,
                evidence_keys["proof"]: proofs["outer_corner"] if candidate["outer_supported"] else proofs["corroborated_inner_surface"],
                evidence_keys["corroborating_corners"]: peers if corroborated else [],
            }
        )
        for point in actual:
            px[point] = matte
        metadata[cleanup_keys["removed_pixels"]] += len(actual)
        surface_radius = _surface_radius(candidate, inner_keys)
        metadata[cleanup_keys["corners"]][name] = max(radius[name], extent + 1, surface_radius)
        metadata[cleanup_keys["regions"]].append(
            {
                region_keys["corner"]: name,
                region_keys["box"]: [min(x for x, _ in actual), min(y for _, y in actual), max(x for x, _ in actual) + 1, max(y for _, y in actual) + 1],
                region_keys["removed_pixels"]: len(actual),
            }
        )


def _add_candidate(proposed, x0, y0, sx, sy, island, name, extent, outer_supported, surface, outside_surface) -> None:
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


def _corner_shape(horizontal, vertical, limits, outer_corners, name, extent, surface, inner_keys, island) -> tuple[bool, bool]:
    curved = all(
        sum(after < before for before, after in pairwise(profile)) >= limits["curve_min_steps"]
        and len({before - after for before, after in pairwise(profile)}) > 1
        for profile in (horizontal, vertical)
    )
    palette_shape = (
        curved
        and max(len(horizontal), len(vertical)) <= RING_RATIO * min(len(horizontal), len(vertical))
        and not (outer_corners[name] and extent > outer_corners[name] + CONTROL_PAD)
        and not any(value > min(profile[: index + 1]) + CONTROL_PAD for profile in (horizontal, vertical) for index, value in enumerate(profile))
    )
    outside_surface = surface[inner_keys["supported"]] and all(
        v < len(surface["horizontal"]) and u < surface["horizontal"][v] and u < len(surface["vertical"]) and v < surface["vertical"][u] for u, v in island
    )
    return palette_shape, outside_surface


def _corner_evidence(
    islands, framed, side_keys, adjoining, px, x0, y0, sx, sy, reach, metadata, cleanup_keys, name, evidence_keys, outer_supported
) -> tuple[set, int, list, list, dict]:
    island = islands[0]
    extent = max(max(u for u, _ in island), max(v for _, v in island))
    horizontal = [-1] * (max(v for _, v in island) + 1)
    vertical = [-1] * (max(u for u, _ in island) + 1)
    for u, v in island:
        horizontal[v] = max(horizontal[v], u)
        vertical[u] = max(vertical[u], v)
    arc = _corner_arc(horizontal, vertical)
    inside = [tuple(bytes.fromhex(framed[side][side_keys["inside_colour"]][1:])) for side in adjoining]
    surface = _corner_surface(px, x0, y0, sx, sy, reach, inside)
    metadata[cleanup_keys["corner_evidence"]][name] = {
        evidence_keys["accepted"]: False,
        evidence_keys["outer_supported"]: outer_supported,
        evidence_keys["palette_envelope"]: arc,
        evidence_keys["inner_surface"]: {key: value for key, value in surface.items() if key not in ("horizontal", "vertical")},
    }
    return island, extent, horizontal, vertical, surface


def _corner_islands(points, x0, y0, sx, sy, reach, width, height, metadata, cleanup_keys) -> list[set]:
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
        metadata[cleanup_keys["sample_excludes"]].append(
            [
                max(0, min(x for x, _ in actual_edge) - padding),
                max(0, min(y for _, y in actual_edge) - padding),
                min(width, max(x for x, _ in actual_edge) + padding + 1),
                min(height, max(y for _, y in actual_edge) + padding + 1),
            ]
        )
    return islands


def _corner_reach(
    sx, sy, sides, framed, side_keys, width, height, radius, name, outer_corners, limits, thickness, px, x0, y0
) -> tuple[tuple, list, list, int, set]:
    adjoining = (sides["left"] if sx > 0 else sides["right"], sides["top"] if sy > 0 else sides["bottom"])
    palette = [tuple(bytes.fromhex(framed[side][side_keys["ring_colour"]][1:])) for side in adjoining]
    exterior = [tuple(bytes.fromhex(framed[side][side_keys["exterior_colour"]][1:])) for side in adjoining]
    limit = max(1, min(width, height) // 2)
    measured = max(radius[name], outer_corners[name])
    reach = min(limit, (measured or math.ceil(limit * DIAGONAL)) + limits["reach_thickness_factor"] * thickness)
    points = {(u, v) for v in range(reach) for u in range(reach) if _frame_pixel(px[x0 + u * sx, y0 + v * sy], palette)}
    return adjoining, palette, exterior, reach, points


def _corner_starts(corner_names, width, height) -> dict:
    starts = {
        corner_names["top_left"]: (0, 0, 1, 1),
        corner_names["top_right"]: (width - 1, 0, -1, 1),
        corner_names["bottom_left"]: (0, height - 1, 1, -1),
        corner_names["bottom_right"]: (width - 1, height - 1, -1, -1),
    }
    return starts


def _proposed_corners(names, held, framed, thickness, outer, outer_corners, radius, raw, px, width, height, metadata) -> list[dict]:
    sides, side_keys, limits, reasons = names["sides"], names["finding"], names["limits"], names["cleanup"]["reasons"]
    cleanup_keys, corner_names, evidence_keys, inner_keys = held["frame_cleanup"], held["corner_names"], held["corner_evidence"], held["inner_surface"]
    uncertain_keys = held["cleanup_uncertain"]
    starts = _corner_starts(corner_names, width, height)
    proposed = []
    for name, (x0, y0, sx, sy) in starts.items():
        adjoining, palette, exterior, reach, points = _corner_reach(
            sx, sy, sides, framed, side_keys, width, height, radius, name, outer_corners, limits, thickness, px, x0, y0
        )
        islands = _corner_islands(points, x0, y0, sx, sy, reach, width, height, metadata, cleanup_keys)
        if not islands:
            continue
        outer_point = (outer[0] if sx > 0 else outer[2] - 1, outer[1] if sy > 0 else outer[3] - 1)
        outside = any(not is_far(raw[outer_point], colour, FRAME_TOLERANCE) for colour in exterior)
        outer_supported = outside and all(is_far(raw[outer_point], colour, CONTENT_TOLERANCE) for colour in palette)
        if len(islands) != 1:
            metadata[cleanup_keys["uncertain"]].append({uncertain_keys["corner"]: name, uncertain_keys["reason"]: reasons["corner_geometry_unresolved"]})
            continue
        island, extent, horizontal, vertical, surface = _corner_evidence(
            islands, framed, side_keys, adjoining, px, x0, y0, sx, sy, reach, metadata, cleanup_keys, name, evidence_keys, outer_supported
        )
        palette_shape, outside_surface = _corner_shape(horizontal, vertical, limits, outer_corners, name, extent, surface, inner_keys, island)
        if (
            extent >= reach - 1
            or not (palette_shape or outside_surface)
            or (surface[inner_keys["supported"]] and not outside_surface)
            or surface.get(inner_keys["reason"]) == reasons["inner_frontier_nonconvex"]
            or (
                surface.get(inner_keys["reason"]) == reasons["inner_frontier_curvature_unresolved"]
                and extent > limits["curvature_pad_factor"] * CONTROL_PAD + 1
            )
        ):
            metadata[cleanup_keys["uncertain"]].append({uncertain_keys["corner"]: name, uncertain_keys["reason"]: reasons["frame_connected_content"]})
            continue
        _add_candidate(proposed, x0, y0, sx, sy, island, name, extent, outer_supported, surface, outside_surface)
    return proposed


def _frame_outer(image, finding, keys, side_keys, sides, metadata, cleanup_keys) -> tuple[dict, int, tuple, dict]:
    framed = finding[keys["sides"]]
    thickness = max(side[side_keys["inner_depth"]] - side[side_keys["outer_depth"]] for side in framed.values())
    outer = (
        framed[sides["left"]][side_keys["outer_depth"]],
        framed[sides["top"]][side_keys["outer_depth"]],
        image.width - framed[sides["right"]][side_keys["outer_depth"]],
        image.height - framed[sides["bottom"]][side_keys["outer_depth"]],
    )
    outer_corners = rounding.corners(box_parsing.crop(image, outer))
    metadata[cleanup_keys["outer_box"]] = list(outer)
    metadata[cleanup_keys["outer_corners"]] = outer_corners
    return framed, thickness, outer, outer_corners


def _corner_surface(px, x0: int, y0: int, sx: int, sy: int, reach: int, colours: list[tuple]) -> dict:
    names = framing_data()
    reasons, limits, digits = names["cleanup"]["reasons"], names["limits"], names["precision"]["bow"]
    keys, frontier_keys = records()["inner_surface"], records()["frontier"]
    unsupported = {keys["supported"]: False}
    if is_far(colours[0], colours[1], CONTENT_TOLERANCE):
        return {**unsupported, keys["reason"]: reasons["inner_surfaces_differ"]}
    colour = median_colour(colours)
    surface = {(u, v) for v in range(reach) for u in range(reach) if not is_far(px[x0 + u * sx, y0 + v * sy], colour, CONTENT_TOLERANCE)}
    connected = {(u, v) for u, v in surface if u == reach - 1 or v == reach - 1}
    stack = list(connected)
    while stack:
        u, v = stack.pop()
        for other in ((u - 1, v), (u + 1, v), (u, v - 1), (u, v + 1)):
            if other in surface and other not in connected:
                connected.add(other)
                stack.append(other)
    if len(connected) < CANVAS_MIN_SHARE * reach * reach:
        return {**unsupported, keys["reason"]: reasons["insufficient_inner_surface"]}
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
                return {**unsupported, keys["reason"]: reasons["inner_surface_incomplete"]}
            profile.append(first)
            if not first:
                break
        if len(profile) < SMALL_TEXT or profile[-1] or profile[0] < SMALL_TEXT:
            return {**unsupported, keys["reason"]: reasons["no_bounded_inner_frontier"]}
        bows = [profile[0] * (1 - index / (len(profile) - 1)) - value for index, value in enumerate(profile)]
        parts = limits["bow_middle_parts"]
        middle = bows[len(profile) // parts : limits["bow_middle_last"] * len(profile) // parts + 1]
        monotone = not any(value > min(profile[: index + 1]) + CONTROL_PAD for index, value in enumerate(profile))
        proof.append(
            {
                frontier_keys["extent"]: len(profile),
                frontier_keys["first"]: profile[0],
                frontier_keys["median_bow"]: round(statistics.median(middle), digits),
                frontier_keys["minimum_bow"]: round(min(bows), digits),
            }
        )
        profiles.append(profile)
        if not monotone or min(bows) < -CONTROL_PAD:
            return {**unsupported, keys["reason"]: reasons["inner_frontier_nonconvex"], keys["frontiers"]: proof}
        if statistics.median(middle) < CONTROL_PAD:
            return {**unsupported, keys["reason"]: reasons["inner_frontier_curvature_unresolved"], keys["frontiers"]: proof}
    return {keys["supported"]: True, keys["frontiers"]: proof, "horizontal": profiles[0], "vertical": profiles[1]}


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
    digits, keys = framing_data()["precision"]["error"], records()["palette_envelope"]
    return {
        keys["supported"]: arc_error + CONTROL_PAD / scale < line_error,
        keys["arc_error"]: round(arc_error, digits),
        keys["line_error"]: round(line_error, digits),
    }


def _frame_pixel(pixel: tuple[int, int, int], palette: list[tuple]) -> bool:
    return any(
        not is_far(pixel, colour, CONTENT_TOLERANCE)
        or (
            max(colour) <= INK
            and sum(pixel) <= sum(colour)
            and max(pixel) - min(pixel) <= max(colour) - min(colour) + framing_data()["limits"]["palette_spread_factor"] * FRAME_TOLERANCE
        )
        for colour in palette
    )
