import json

from PIL import Image

from ....errors import ProjectError
from ..constants import (
    Box,
    framing_data,
    messages,
)


def parse_box(text: str, size: tuple[int, int]) -> Box:
    texts = messages()["boxes"]
    parts = [p.strip() for p in text.split(framing_data()["box"]["separator"])]
    if len(parts) != 4 or not all(p.lstrip("-").isdigit() for p in parts):
        raise ProjectError(texts["box"].format(text=text))
    left, top, right, bottom = (int(p) for p in parts)
    if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        raise ProjectError(texts["bounds"].format(text=text, width=size[0], height=size[1]))
    return left, top, right, bottom


def parse_regions(text: str, size: tuple[int, int], option: str | None = None) -> list[Box]:
    if option is None:
        option = framing_data()["options"]["regions"]
    texts = messages()["boxes"]
    try:
        regions = json.loads(text)
    except (TypeError, ValueError, RecursionError) as error:
        raise ProjectError(texts["regions_json"].format(option=option, error=error)) from None
    if not isinstance(regions, list):
        raise ProjectError(texts["regions_array"].format(option=option))
    found = []
    for index, region in enumerate(regions):
        if not isinstance(region, list) or len(region) != 4 or any(type(value) is not int for value in region):
            raise ProjectError(texts["regions_entry"].format(option=option, entry=index + 1))
        box = parse_box(framing_data()["box"]["separator"].join(map(str, region)), size)
        if box not in found:
            found.append(box)
    return found


def crop(image: Image.Image, box: Box) -> Image.Image:
    return image.crop(box)


def inset_box(radius: int, at: int) -> int:
    if radius <= 0 or at >= radius:
        return 0
    return int(radius - (radius**2 - (radius - at) ** 2) ** 0.5) + 2
