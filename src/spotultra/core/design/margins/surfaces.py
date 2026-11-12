import json
import math
from itertools import pairwise

from ....errors import ProjectError
from ..framing.boxes import parse_box
from ..framing.rounding import validate_radius
from ..shades import hex_colour, parse_colour


def parse_surface(text: str, size: tuple[int, int] | None = None) -> dict:
    try:
        surface = json.loads(text, object_pairs_hook=_surface_object)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(f"background surface must be a JSON object: {error}") from None
    return surface_choice(surface, size)


def _surface_object(pairs: list[tuple]) -> dict:
    found = {}
    for key, value in pairs:
        if key in found:
            raise ProjectError(f"background surface repeats {key!r}")
        found[key] = value
    return found


def surface_choice(surface: dict, size: tuple[int, int] | None) -> dict:
    if not isinstance(surface, dict) or set(surface) - {"box", "points", "radius", "colour", "gradient"}:
        raise ProjectError("background surface needs one box or points shape and one colour or gradient paint")
    if ("box" in surface) == ("points" in surface) or ("colour" in surface) == ("gradient" in surface):
        raise ProjectError("background surface needs exactly one box or points shape and exactly one colour or gradient paint")
    if "box" in surface:
        box = surface["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box):
            raise ProjectError("background surface box needs four whole pixel coordinates")
        bounds = parse_box(",".join(map(str, box)), size or (box[2], box[3]))
        radius = surface.get("radius", 0)
        radii = [radius] * 4 if type(radius) is int else radius
        if not isinstance(radii, list) or len(radii) != 4:
            raise ProjectError("background surface radius needs one whole number or four in top-left, top-right, bottom-right, bottom-left order")
        found = {"box": list(bounds), "radius": [validate_radius(value, (bounds[2] - bounds[0], bounds[3] - bounds[1])) for value in radii]}
    else:
        if "radius" in surface:
            raise ProjectError("background polygon points cannot have a radius")
        points = surface["points"]
        if not isinstance(points, list) or len(points) < 3:
            raise ProjectError("background polygon needs at least three distinct vertices")
        points = [_surface_point(point, size, integer=True) for point in points]
        _surface_polygon(points)
        found = {"points": points}
    if "colour" in surface:
        found["colour"] = hex_colour(parse_colour(surface["colour"]))
    else:
        gradient = surface["gradient"]
        if not isinstance(gradient, dict) or set(gradient) != {"from", "to", "stops"}:
            raise ProjectError("background gradient needs from, to and stops")
        first, last = (_surface_point(gradient[key], size, bounded=False) for key in ("from", "to"))
        distance = math.hypot(last[0] - first[0], last[1] - first[1])
        if not distance or not math.isfinite(distance):
            raise ProjectError("background gradient endpoints must define a finite nonzero direction")
        stops = gradient["stops"]
        if not isinstance(stops, list) or len(stops) < 2:
            raise ProjectError("background gradient needs at least two colour stops")
        normalized = []
        for stop in stops:
            if not isinstance(stop, list) or len(stop) != 2:
                raise ProjectError("background gradient stop must be [position, colour]")
            position = _surface_number(stop[0])
            if not 0 <= position <= 1 or (normalized and position <= normalized[-1][0]):
                raise ProjectError("background gradient stops must increase strictly between zero and one")
            normalized.append([position, hex_colour(parse_colour(stop[1]))])
        if normalized[0][0] != 0 or normalized[-1][0] != 1:
            raise ProjectError("background gradient stops must include zero and one endpoints")
        found["gradient"] = {"from": first, "to": last, "stops": normalized}
    return found


def _surface_number(value) -> float:
    if type(value) not in (int, float):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers")
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers") from None
    if not math.isfinite(number):
        raise ProjectError("background surface coordinates and stop positions must be finite numbers")
    return number


def _surface_point(point, size: tuple[int, int] | None, integer: bool = False, bounded: bool = True) -> list:
    if not isinstance(point, list) or len(point) != 2 or (integer and any(type(value) is not int for value in point)):
        description = "two whole pixel coordinates" if integer else "two finite coordinates"
        raise ProjectError(f"background surface point needs {description}")
    values = point[:] if integer else [_surface_number(value) for value in point]
    if bounded and any(value < 0 or (size is not None and value > size[index]) for index, value in enumerate(values)):
        raise ProjectError("background surface points must lie within the canvas")
    return values


def _surface_polygon(points: list[list[int]]) -> None:
    if len({tuple(point) for point in points}) != len(points):
        raise ProjectError("background polygon vertices must be distinct; the closing edge is implicit")
    edges = list(pairwise([*points, points[0]]))
    if not sum(first[0] * last[1] - last[0] * first[1] for first, last in edges):
        raise ProjectError("background polygon must enclose nonzero area")

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, c):
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    for index, (a, b) in enumerate(edges):
        previous = points[index - 1]
        if turn(previous, a, b) == 0 and (a[0] - previous[0]) * (b[0] - a[0]) + (a[1] - previous[1]) * (b[1] - a[1]) < 0:
            raise ProjectError("background polygon edges cannot double back")
        for other, (c, d) in enumerate(edges[index + 1 :], index + 1):
            if other == index + 1 or (index == 0 and other == len(edges) - 1):
                continue
            abc, abd, cda, cdb = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
            crossing = abc * abd < 0 and cda * cdb < 0
            touching = any(
                value == 0 and on_segment(first, last, point) for value, first, last, point in ((abc, a, b, c), (abd, a, b, d), (cda, c, d, a), (cdb, c, d, b))
            )
            if crossing or touching:
                raise ProjectError("background polygon edges cannot cross or touch nonadjacent edges")
