import json
import math
from itertools import pairwise

from .... import config
from ....errors import ProjectError
from ..framing.boxes import parse_box
from ..framing.rounding import validate_radius
from ..shades import hex_colour, parse_colour

MESSAGES_PATH = ("messages", "core", "design.yaml")
FRAMING_PATH = ("design", "framing.yaml")
RECORDS_PATH = ("example", "records.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["surfaces"]


def parse_surface(text: str, size: tuple[int, int] | None = None) -> dict:
    try:
        surface = json.loads(text, object_pairs_hook=_surface_object)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(_texts()["json"].format(error=error)) from None
    return surface_choice(surface, size)


def _surface_object(pairs: list[tuple]) -> dict:
    found = {}
    for key, value in pairs:
        if key in found:
            raise ProjectError(_texts()["repeats"].format(key=key))
        found[key] = value
    return found


def surface_choice(surface: dict, size: tuple[int, int] | None) -> dict:
    texts = _texts()
    held = config.data(*RECORDS_PATH)
    keys, gradient_keys = held["surface"], held["gradient"]
    if not isinstance(surface, dict) or set(surface) - set(keys.values()):
        raise ProjectError(texts["shape_and_paint"])
    if (keys["box"] in surface) == (keys["points"] in surface) or (keys["colour"] in surface) == (keys["gradient"] in surface):
        raise ProjectError(texts["exactly_one"])
    if keys["box"] in surface:
        box = surface[keys["box"]]
        if not isinstance(box, list) or len(box) != 4 or any(type(value) is not int for value in box):
            raise ProjectError(texts["box"])
        bounds = parse_box(config.data(*FRAMING_PATH)["box"]["separator"].join(map(str, box)), size or (box[2], box[3]))
        radius = surface.get(keys["radius"], 0)
        radii = [radius] * 4 if type(radius) is int else radius
        if not isinstance(radii, list) or len(radii) != 4:
            raise ProjectError(texts["radius"])
        found = {keys["box"]: list(bounds), keys["radius"]: [validate_radius(value, (bounds[2] - bounds[0], bounds[3] - bounds[1])) for value in radii]}
    else:
        if keys["radius"] in surface:
            raise ProjectError(texts["polygon_radius"])
        points = surface[keys["points"]]
        if not isinstance(points, list) or len(points) < 3:
            raise ProjectError(texts["polygon_vertices"])
        points = [_surface_point(point, size, integer=True) for point in points]
        _surface_polygon(points)
        found = {keys["points"]: points}
    if keys["colour"] in surface:
        found[keys["colour"]] = hex_colour(parse_colour(surface[keys["colour"]]))
    else:
        gradient = surface[keys["gradient"]]
        if not isinstance(gradient, dict) or set(gradient) != set(gradient_keys.values()):
            raise ProjectError(texts["gradient"])
        first, last = (_surface_point(gradient[key], size, bounded=False) for key in (gradient_keys["from"], gradient_keys["to"]))
        distance = math.hypot(last[0] - first[0], last[1] - first[1])
        if not distance or not math.isfinite(distance):
            raise ProjectError(texts["gradient_direction"])
        stops = gradient[gradient_keys["stops"]]
        if not isinstance(stops, list) or len(stops) < 2:
            raise ProjectError(texts["gradient_stops"])
        normalized = []
        for stop in stops:
            if not isinstance(stop, list) or len(stop) != 2:
                raise ProjectError(texts["gradient_stop"])
            position = _surface_number(stop[0])
            if not 0 <= position <= 1 or (normalized and position <= normalized[-1][0]):
                raise ProjectError(texts["stops_increase"])
            normalized.append([position, hex_colour(parse_colour(stop[1]))])
        if normalized[0][0] != 0 or normalized[-1][0] != 1:
            raise ProjectError(texts["stops_endpoints"])
        found[keys["gradient"]] = {gradient_keys["from"]: first, gradient_keys["to"]: last, gradient_keys["stops"]: normalized}
    return found


def _surface_number(value) -> float:
    if type(value) not in (int, float):
        raise ProjectError(_texts()["numbers"])
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise ProjectError(_texts()["numbers"]) from None
    if not math.isfinite(number):
        raise ProjectError(_texts()["numbers"])
    return number


def _surface_point(point, size: tuple[int, int] | None, integer: bool = False, bounded: bool = True) -> list:
    if not isinstance(point, list) or len(point) != 2 or (integer and any(type(value) is not int for value in point)):
        texts = _texts()
        description = texts["point_whole"] if integer else texts["point_finite"]
        raise ProjectError(texts["point"].format(description=description))
    values = point[:] if integer else [_surface_number(value) for value in point]
    if bounded and any(value < 0 or (size is not None and value > size[index]) for index, value in enumerate(values)):
        raise ProjectError(_texts()["points_within"])
    return values


def _surface_polygon(points: list[list[int]]) -> None:
    texts = _texts()
    if len({tuple(point) for point in points}) != len(points):
        raise ProjectError(texts["polygon_distinct"])
    edges = list(pairwise([*points, points[0]]))
    if not sum(first[0] * last[1] - last[0] * first[1] for first, last in edges):
        raise ProjectError(texts["polygon_area"])

    def turn(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_segment(a, b, c):
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    for index, (a, b) in enumerate(edges):
        previous = points[index - 1]
        if turn(previous, a, b) == 0 and (a[0] - previous[0]) * (b[0] - a[0]) + (a[1] - previous[1]) * (b[1] - a[1]) < 0:
            raise ProjectError(texts["polygon_double_back"])
        for other, (c, d) in enumerate(edges[index + 1 :], index + 1):
            if other == index + 1 or (index == 0 and other == len(edges) - 1):
                continue
            abc, abd, cda, cdb = turn(a, b, c), turn(a, b, d), turn(c, d, a), turn(c, d, b)
            crossing = abc * abd < 0 and cda * cdb < 0
            touching = any(
                value == 0 and on_segment(first, last, point) for value, first, last, point in ((abc, a, b, c), (abd, a, b, d), (cda, c, d, a), (cdb, c, d, b))
            )
            if crossing or touching:
                raise ProjectError(texts["polygon_cross"])
