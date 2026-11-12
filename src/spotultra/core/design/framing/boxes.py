import json

from PIL import Image

from ....errors import ProjectError
from ..constants import (
    Box,
)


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


def crop(image: Image.Image, box: Box) -> Image.Image:
    return image.crop(box)


def inset_box(radius: int, at: int) -> int:
    if radius <= 0 or at >= radius:
        return 0
    return int(radius - (radius**2 - (radius - at) ** 2) ** 0.5) + 2
