import statistics

from PIL import Image, ImageChops

from ...errors import ProjectError
from .constants import QUANTUM, WHITE, Box, constants_data, messages


def hex_colour(colour: tuple[int, int, int]) -> str:
    form = constants_data()["shades"]["colour"]
    return form["prefix"] + "".join(form["channel"].format(c) for c in colour)


def parse_colour(text: str) -> tuple[int, int, int]:
    form = constants_data()["shades"]["colour"]
    if not isinstance(text, str) or len(text) != form["length"] or text[0] != form["prefix"] or any(c not in form["digits"] for c in text[1:]):
        raise ProjectError(messages()["shades"]["colour"])
    return tuple(bytes.fromhex(text[1:]))


def canvas_colour(image: Image.Image, box: Box) -> tuple[int, int, int]:
    return _dominant(image, box, True)


def tone(image: Image.Image, box: Box) -> tuple[int, int, int]:
    return _dominant(image, box, False)


def dominant(points: list[tuple]) -> tuple[int, int, int]:
    buckets: dict[tuple, list] = {}
    for point in points:
        buckets.setdefault(tuple(c // QUANTUM for c in point), []).append(point)
    return median_colour(max(buckets.values(), key=len))


def _dominant(image: Image.Image, box: Box, white: bool) -> tuple[int, int, int]:
    px = image.load()
    stride = constants_data()["shades"]["sample_stride"]
    points = [px[x, y] for y in range(box[1], box[3], stride) for x in range(box[0], box[2], stride)]
    kept = points if white else [point for point in points if not is_white(point)]
    return dominant(kept) if kept else median_colour(points)


def colour_share(image: Image.Image, box: Box, colour: tuple, tolerance: int) -> float:
    px = image.load()
    stride = constants_data()["shades"]["sample_stride"]
    points = [(x, y) for y in range(box[1], box[3], stride) for x in range(box[0], box[2], stride)]
    return sum(not is_far(px[x, y], colour, tolerance) for x, y in points) / max(len(points), 1)


def is_white(p: tuple) -> bool:
    return min(p) > WHITE


def is_far(a: tuple, b: tuple, tolerance: int) -> bool:
    return colour_distance(a, b) > tolerance


def median_colour(points: list) -> tuple[int, int, int]:
    channels = []
    for channel in range(3):
        value = statistics.median(point[channel] for point in points)
        channels.append(int(value) + int(value != int(value) and points[0][channel] > value))
    return tuple(channels)


def near_mask(image: Image.Image, colour: tuple, tolerance: float) -> Image.Image:
    red, green, blue = ImageChops.difference(image.convert("RGB"), Image.new("RGB", image.size, tuple(int(c) for c in colour))).split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value <= tolerance else 0)


def line_shares(mask: Image.Image, vertical: bool) -> list[float]:
    size = (1, mask.height) if vertical else (mask.width, 1)
    return [value / 255 for value in mask.resize(size, Image.Resampling.BOX).getdata()]


def colour_distance(first: tuple, second: tuple) -> float:
    return max(abs(a - b) for a, b in zip(first, second, strict=True))
