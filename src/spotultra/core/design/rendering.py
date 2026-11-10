from PIL import Image, ImageChops, ImageDraw

from .constants import TRANSPARENT, Box


def render(canvas: Image.Image, regions: list[Box], excludes: list[Box]) -> Image.Image:
    out = Image.new("RGBA", canvas.size, TRANSPARENT)
    for box in regions:
        out.paste(canvas.crop(box), box[:2])
    for box in excludes:
        out.paste(TRANSPARENT, box)
    return out


def inspect_layer(canvas: Image.Image, image: Image.Image, regions: list[Box], excludes: list[Box]) -> dict:
    expected = Image.new("L", canvas.size, 0)
    draw = ImageDraw.Draw(expected)
    for boxes, fill in ((regions, 255), (excludes, 0)):
        for left, top, right, bottom in boxes:
            draw.rectangle((left, top, right - 1, bottom - 1), fill=fill)
    size_matches, mode_matches = image.size == canvas.size, image.mode == "RGBA"
    alpha = image.getchannel("A") if mode_matches else None
    result = {
        "size": list(image.size),
        "canvas_size": list(canvas.size),
        "mode": image.mode,
        "size_matches": size_matches,
        "mode_matches": mode_matches,
        "matches_geometry": None,
        "matches_source_pixels": None,
        "matches": False,
        "expected_opaque_pixels": expected.histogram()[255],
        "actual_opaque_pixels": alpha.histogram()[255] if alpha is not None else None,
        "missing_pixels": None,
        "unexpected_pixels": None,
        "changed_source_pixels": None,
        "mismatch_box": None,
        "issues": [name for valid, name in ((size_matches, "unexpected-size"), (mode_matches, "unexpected-mode")) if not valid],
    }
    if not size_matches or not mode_matches:
        return result
    missing = ImageChops.multiply(expected, alpha.point(lambda value: 255 if value != 255 else 0))
    unexpected = ImageChops.multiply(ImageChops.invert(expected), alpha.point(lambda value: 255 if value else 0))
    red, green, blue = ImageChops.difference(canvas.convert("RGB"), image.convert("RGB")).split()
    changed = ImageChops.multiply(expected, ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value else 0))
    result.update(
        missing_pixels=missing.histogram()[255],
        unexpected_pixels=unexpected.histogram()[255],
        changed_source_pixels=changed.histogram()[255],
    )
    result["matches_geometry"] = result["missing_pixels"] == result["unexpected_pixels"] == 0
    result["matches_source_pixels"] = result["changed_source_pixels"] == 0
    result["matches"] = result["matches_geometry"] and result["matches_source_pixels"]
    bounds = ImageChops.lighter(ImageChops.lighter(missing, unexpected), changed).getbbox()
    result["mismatch_box"] = list(bounds) if bounds else None
    return result
